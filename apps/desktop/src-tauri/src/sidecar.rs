//! The two programs the app starts, as separate processes (ADR 0243 section 1): its own release's `tranibor` and,
//! off Windows, `tranibor-outpost`. The app never calls a `tranibor` found on `PATH`, so the two read the same
//! version of `local-status.schema.json`. Started from Rust only: no window is granted a shell or a process plugin.

use std::ffi::OsString;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdout, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;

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

/// A sidecar that stays up, or that is read while it works: `tranibor-outpost run`, and `personal enrol --json`,
/// whose first line must reach the person before the command ends. Its standard input is closed (nothing is
/// ever written to it), its standard output is read line by line and its standard error is kept, bounded.
pub trait Process: Send {
    /// The next line of standard output, or `None` once it is closed.
    fn read_line(&mut self) -> io::Result<Option<String>>;
    /// The exit code if the process has ended (`Some(None)`: ended by a signal), `None` while it runs.
    fn try_wait(&mut self) -> io::Result<Option<Option<i32>>>;
    /// Waits for the end; the code (`None`: ended by a signal) and the last line of standard error.
    fn wait(&mut self) -> io::Result<(Option<i32>, String)>;
    /// Asks it to end (SIGTERM off Windows), waits a few seconds, then kills it.
    fn stop(&mut self);
    /// The operating system's number of the process, so that another thread can end it (`EnrolHandle`).
    fn id(&self) -> Option<u32> {
        None
    }
}

pub trait Launcher {
    fn start(&self, program: Program, args: &[String]) -> io::Result<Box<dyn Process>>;
}

/// What is kept of a sidecar's standard error: enough for the last line, never an unbounded buffer.
const STDERR_KEPT: usize = 16 * 1024;

pub struct ChildProcess {
    child: Child,
    lines: BufReader<ChildStdout>,
    stderr: Arc<Mutex<Vec<u8>>>,
}

impl Launcher for CommandSidecar {
    fn start(&self, program: Program, args: &[String]) -> io::Result<Box<dyn Process>> {
        let mut child = Command::new(self.path(program))
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()?;
        let stdout = child.stdout.take().expect("piped");
        let mut stderr_pipe = child.stderr.take().expect("piped");
        let stderr = Arc::new(Mutex::new(Vec::new()));
        let kept = Arc::clone(&stderr);
        // Drained on its own thread, so a child that writes a lot to it never blocks on a full pipe.
        std::thread::spawn(move || {
            let mut chunk = [0u8; 2048];
            while let Ok(read) = stderr_pipe.read(&mut chunk) {
                if read == 0 {
                    break;
                }
                let mut buffer = kept.lock().expect("stderr");
                if buffer.len() < STDERR_KEPT {
                    buffer.extend_from_slice(&chunk[..read]);
                }
            }
        });
        Ok(Box::new(ChildProcess { child, lines: BufReader::new(stdout), stderr }))
    }
}

impl Process for ChildProcess {
    fn read_line(&mut self) -> io::Result<Option<String>> {
        let mut line = String::new();
        // A line is bounded: a sidecar of another release that never ends one is an error, not memory.
        let read = (&mut self.lines).take(64 * 1024).read_line(&mut line)?;
        Ok((read > 0).then(|| line.trim_end_matches(['\r', '\n']).to_owned()))
    }

    fn try_wait(&mut self) -> io::Result<Option<Option<i32>>> {
        Ok(self.child.try_wait()?.map(|status| status.code()))
    }

    fn wait(&mut self) -> io::Result<(Option<i32>, String)> {
        let status = self.child.wait()?;
        // The drain thread ends with the pipe; give it a moment to hand over what was left.
        std::thread::sleep(Duration::from_millis(50));
        let buffer = self.stderr.lock().expect("stderr");
        let text = String::from_utf8_lossy(&buffer);
        let last = text.lines().rev().find(|line| !line.trim().is_empty()).unwrap_or("").trim().to_owned();
        Ok((status.code(), last))
    }

    fn id(&self) -> Option<u32> {
        Some(self.child.id())
    }

    fn stop(&mut self) {
        #[cfg(unix)]
        {
            let _ = Command::new("kill").arg("-TERM").arg(self.child.id().to_string()).status();
            for _ in 0..50 {
                if matches!(self.child.try_wait(), Ok(Some(_))) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
