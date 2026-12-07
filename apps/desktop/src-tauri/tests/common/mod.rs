//! A fake CLI sidecar: it replays the fixtures, in order, for each command, and records every call.
#![allow(dead_code)]

use std::cell::RefCell;
use std::collections::{HashMap, VecDeque};
use std::io;
use tranibor_desktop::sidecar::{Output, Program, Sidecar};

pub type Call = (Program, Vec<String>, Option<Vec<u8>>);

pub fn fixture(name: &str) -> String {
    let path = format!("{}/tests/fixtures/{name}.json", env!("CARGO_MANIFEST_DIR"));
    std::fs::read_to_string(&path).unwrap_or_else(|error| panic!("{path}: {error}"))
}

#[derive(Default)]
pub struct FakeCli {
    /// The answers of each command, keyed by its verb (`doctor`, `init`, `up`, `open`, `status`, `down`), in order;
    /// the last one is repeated.
    answers: RefCell<HashMap<String, VecDeque<Output>>>,
    pub calls: RefCell<Vec<Call>>,
}

pub fn said(code: i32, stdout: &str, stderr: &str) -> Output {
    Output { code: Some(code), stdout: stdout.to_owned(), stderr: stderr.to_owned() }
}

impl FakeCli {
    pub fn on(self, verb: &str, answer: Output) -> Self {
        self.answers.borrow_mut().entry(verb.to_owned()).or_default().push_back(answer);
        self
    }

    pub fn verbs(&self) -> Vec<String> {
        self.calls
            .borrow()
            .iter()
            .filter(|(program, _, _)| *program == Program::Tranibor)
            .map(|(_, args, _)| args[1].clone())
            .collect()
    }

    pub fn arguments_of(&self, verb: &str) -> Vec<Vec<String>> {
        self.calls
            .borrow()
            .iter()
            .filter(|(program, args, _)| *program == Program::Tranibor && args[1] == verb)
            .map(|(_, args, _)| args.clone())
            .collect()
    }
}

impl Sidecar for &FakeCli {
    fn run(&self, program: Program, args: &[String], stdin: Option<&[u8]>) -> io::Result<Output> {
        self.calls.borrow_mut().push((program, args.to_vec(), stdin.map(<[u8]>::to_vec)));
        let verb = args.get(1).cloned().unwrap_or_default();
        let mut answers = self.answers.borrow_mut();
        let queue =
            answers.get_mut(&verb).unwrap_or_else(|| panic!("the fake CLI was not told about `{verb}`"));
        Ok(if queue.len() > 1 { queue.pop_front().unwrap() } else { queue.front().cloned().unwrap() })
    }
}
