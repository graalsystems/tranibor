//! The two programs the app starts, as separate processes (ADR 0243 section 1): its own release's `tranibor` and,
//! off Windows, `tranibor-outpost`. The app never calls a `tranibor` found on `PATH`, so the two read the same
//! version of `local-status.schema.json`. Started from Rust only: no window is granted a shell or a process plugin.

use std::ffi::OsString;
use std::io::{self, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Program {
    Tranibor,
    Outpost,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Output {
    pub code: Option<i32>,
    pub stdout: String,
    pub stderr: String,
}

impl Output {
    pub fn success(&self) -> bool {
        self.code == Some(0)
    }
}

pub trait Sidecar {
    /// Runs `program` with `args` to its end. `stdin`, when given, is written to the child's standard input,
    /// which is then closed: it is never an argument and never an environment variable.
    fn run(&self, program: Program, args: &[String], stdin: Option<&[u8]>) -> io::Result<Output>;
}

/// The sidecars that ship beside the app's executable.
#[derive(Debug, Clone)]
pub struct CommandSidecar {
    pub tranibor: PathBuf,
    pub outpost: PathBuf,
}

impl CommandSidecar {
    /// The bundle puts both next to the executable (`bundle.externalBin`, without the target triple).
    pub fn beside_the_executable() -> io::Result<Self> {
        let directory = std::env::current_exe()?
            .parent()
            .map(PathBuf::from)
            .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "the executable has no directory"))?;
        let name = |base: &str| -> OsString {
            if cfg!(windows) {
                format!("{base}.exe").into()
            } else {
                base.into()
            }
        };
        Ok(Self {
            tranibor: directory.join(name("tranibor")),
            outpost: directory.join(name("tranibor-outpost")),
        })
    }

    fn path(&self, program: Program) -> &PathBuf {
        match program {
            Program::Tranibor => &self.tranibor,
            Program::Outpost => &self.outpost,
        }
    }
}

impl Sidecar for CommandSidecar {
    fn run(&self, program: Program, args: &[String], stdin: Option<&[u8]>) -> io::Result<Output> {
        let mut command = Command::new(self.path(program));
        command.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
        command.stdin(if stdin.is_some() { Stdio::piped() } else { Stdio::null() });
        let mut child = command.spawn()?;
        if let (Some(bytes), Some(mut pipe)) = (stdin, child.stdin.take()) {
            // A child that exits before reading closes the pipe; its exit code says why.
            let _ = pipe.write_all(bytes);
            drop(pipe);
        }
        let done = child.wait_with_output()?;
        Ok(Output {
            code: done.status.code(),
            stdout: String::from_utf8_lossy(&done.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&done.stderr).into_owned(),
        })
    }
}
