//! Persistent index creation, dictionary identity and shared read-only snapshots.
use std::fs::File;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use pyo3::PyResult;
use pyo3::exceptions::{PyFileNotFoundError, PyValueError};
use tantivy::directory::error::{DeleteError, LockError, OpenReadError, OpenWriteError};
use tantivy::directory::{
    Directory, DirectoryLock, FileHandle, Lock, META_LOCK, MmapDirectory, WatchCallback,
    WatchHandle, WritePtr,
};
use tantivy::schema::Schema;
use tantivy::{Index, IndexWriter};

use crate::runtime_error;

fn incompatible() -> pyo3::PyErr {
    PyValueError::new_err(
        "incompatible index format or dictionary. Use the original dictionary or rebuild in a new directory",
    )
}

pub fn check_format(index: &Index, format: &str) -> PyResult<()> {
    let meta = index.load_metas().map_err(runtime_error)?;
    if meta.payload.as_deref() != Some(format) {
        return Err(incompatible());
    }
    Ok(())
}

pub fn open(
    path: Option<PathBuf>,
    schema: Schema,
    read_only: bool,
    format: &str,
) -> PyResult<(Index, Option<IndexWriter>)> {
    if read_only {
        let root = path.ok_or_else(|| PyValueError::new_err("read-only mode requires a path"))?;
        if !root.join("meta.json").is_file() {
            return Err(PyFileNotFoundError::new_err("index does not exist"));
        }
        let inner = MmapDirectory::open(&root).map_err(runtime_error)?;
        let index = Index::open(ReadOnly { inner, root }).map_err(runtime_error)?;
        check_format(&index, format)?;
        if index.schema() != schema {
            return Err(incompatible());
        }
        return Ok((index, None));
    }

    let disk = path.is_some();
    let index = if let Some(path) = path {
        std::fs::create_dir_all(&path)?;
        let dir = MmapDirectory::open(path).map_err(runtime_error)?;
        if Index::exists(&dir).map_err(runtime_error)? {
            let index = Index::open(dir).map_err(runtime_error)?;
            if index.schema() != schema {
                return Err(incompatible());
            }
            index
        } else {
            Index::open_or_create(dir, schema).map_err(runtime_error)?
        }
    } else {
        Index::create_in_ram(schema)
    };
    let mut writer = index
        .writer_with_num_threads(1, 32_000_000)
        .map_err(runtime_error)?;
    if disk {
        // Check under the exclusive writer lock. Even an empty directory retains
        // its dictionary identity, so a reader can safely reload future commits.
        let meta = index.load_metas().map_err(runtime_error)?;
        match meta.payload.as_deref() {
            Some(tag) if tag == format => {}
            None if meta.segments.is_empty() && meta.opstamp == 0 => {
                let mut commit = writer.prepare_commit().map_err(runtime_error)?;
                commit.set_payload(format);
                commit.commit().map_err(runtime_error)?;
            }
            _ => return Err(incompatible()),
        }
    }
    Ok((index, Some(writer)))
}

// MmapDirectory opens lock files for writing. Readers only need the shared
// metadata lock while opening segments, including on a read-only filesystem.
#[derive(Debug, Clone)]
struct ReadOnly {
    inner: MmapDirectory,
    root: PathBuf,
}

fn denied() -> io::Error {
    io::Error::new(io::ErrorKind::PermissionDenied, "index is read-only")
}

impl Directory for ReadOnly {
    fn get_file_handle(&self, path: &Path) -> Result<Arc<dyn FileHandle>, OpenReadError> {
        self.inner.get_file_handle(path)
    }

    fn exists(&self, path: &Path) -> Result<bool, OpenReadError> {
        self.inner.exists(path)
    }

    fn atomic_read(&self, path: &Path) -> Result<Vec<u8>, OpenReadError> {
        self.inner.atomic_read(path)
    }

    fn acquire_lock(&self, lock: &Lock) -> Result<DirectoryLock, LockError> {
        if lock.filepath != META_LOCK.filepath {
            return Err(LockError::wrap_io_error(denied()));
        }
        let file = File::open(self.root.join(&lock.filepath)).map_err(LockError::wrap_io_error)?;
        file.lock_shared().map_err(LockError::wrap_io_error)?;
        Ok(DirectoryLock::from(Box::new(file)))
    }

    fn watch(&self, callback: WatchCallback) -> tantivy::Result<WatchHandle> {
        self.inner.watch(callback)
    }

    fn open_write(&self, path: &Path) -> Result<WritePtr, OpenWriteError> {
        Err(OpenWriteError::wrap_io_error(denied(), path.to_owned()))
    }
    fn delete(&self, path: &Path) -> Result<(), DeleteError> {
        Err(DeleteError::IoError {
            io_error: Arc::new(denied()),
            filepath: path.to_owned(),
        })
    }
    fn atomic_write(&self, _: &Path, _: &[u8]) -> io::Result<()> {
        Err(denied())
    }
    fn sync_directory(&self) -> io::Result<()> {
        Err(denied())
    }
}
