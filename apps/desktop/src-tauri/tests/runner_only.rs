//! S89-88: the runner-only mode against a fake `tranibor-outpost` sidecar (a shell script) that records its argument
//! vector, its environment and its standard input. The `tranibor` sidecar given to the mode is a trap: it
//! leaves a mark if it is ever started.

#![cfg(unix)]

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tranibor_desktop::runner_only::{
    health_of, policy_document, route_claude, Claude, Enrolled, Failure, JoinGate, Refusal, Route,
    RunnerOnly, Target, Tick,
};
use tranibor_desktop::sidecar::{CommandSidecar, Launcher, Output, Process, Program, Sidecar};

const CANARY: &str = "sk-ant-oat01-CANARYCANARYCANARYCANARY";
const KEY: &str = "11CZ4YEm-fT0kGZQxXwQrO0cJmEYUaFr0nDT_xd1nc0";
const PLATFORM: &str = "https://tranibor.example.com";

/// The shipped sidecar, started again when the kernel says the script is still open for writing. Every test writes
/// its own fake script and starts it while the other tests start theirs: a `fork` of another thread can hold the
/// write descriptor of this script for an instant, and `execve` then answers ETXTBSY. Real sidecars are never
/// written by the app, so the shipped code does not retry; only this bench does.
struct Retrying(CommandSidecar);

fn unbusy<T>(mut attempt: impl FnMut() -> std::io::Result<T>) -> std::io::Result<T> {
    for _ in 0..200 {
        match attempt() {
            Err(error) if error.kind() == std::io::ErrorKind::ExecutableFileBusy => {
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
            other => return other,
        }
    }
    attempt()
}

impl Sidecar for Retrying {
    fn run(&self, program: Program, args: &[String], stdin: Option<&[u8]>) -> std::io::Result<Output> {
        unbusy(|| self.0.run(program, args, stdin))
    }
}

impl Launcher for Retrying {
    fn start(&self, program: Program, args: &[String]) -> std::io::Result<Box<dyn Process>> {
        unbusy(|| self.0.start(program, args))
    }
}

struct Bench {
    root: tempfile::TempDir,
}

impl Bench {
    /// `pending_uri`: the origin of the sign-in page the fake outpost names.
    fn new(pending_origin: &str) -> Self {
        Self::with(pending_origin, pending_origin)
    }

    /// `address_origin` names `verification_uri`, `complete_origin` names `verification_uri_complete`.
    fn with(address_origin: &str, complete_origin: &str) -> Self {
        let root = tempfile::tempdir().unwrap();
        let script = format!(
            r#"#!/bin/sh
{{ echo "ARGV $*"; env | sed 's/^/ENV /'; }} >> '{root}/record'
case " $* " in
*" personal enrol "*)
  echo $$ > '{root}/enrol.pid'
  if [ -f '{root}/enrol_first' ]; then cat '{root}/enrol_first'; fi
  echo '{{"event":"pending","user_code":"WDJB-MJHT","verification_uri":"{address}/device","verification_uri_complete":"{complete}/device?user_code=WDJB-MJHT","expires_in":900,"fingerprint":"SHA256:{fp}"}}'
  if [ -f '{root}/hang' ]; then exec sleep 30; fi
  if [ -f '{root}/gate' ]; then
    # The person approves only when the test says so; it says so after it was shown the codes.
    n=0
    while [ ! -f '{root}/go' ]; do
      n=$((n+1)); if [ "$n" -gt 100 ]; then exit 9; fi
      sleep 0.05
    done
  fi
  echo '{{"event":"enrolled","instance_id":"i-1","organisation":"acme","outpost":"acme-ada","fingerprint":"SHA256:{fp}","control_plane":"https://door.tranibor.example.com","door_keys":["{key}"],"new_keys":true}}'
  if [ -f '{root}/enrol_exit' ]; then exit "$(cat '{root}/enrol_exit')"; fi
  ;;
*" personal login "*) printf 'STDIN ' >> '{root}/record'; cat >> '{root}/record'; echo >> '{root}/record' ;;
*" doctor "*) cat '{root}/doctor.json' ;;
*" run "*)
  echo $$ >> '{root}/run.pids'
  if [ -f '{root}/run_exit' ]; then exit "$(cat '{root}/run_exit')"; fi
  while [ ! -f '{root}/run_end' ]; do sleep 0.1; done
  exit 1 ;;
esac
"#,
            root = root.path().display(),
            address = address_origin,
            complete = complete_origin,
            fp = "A".repeat(43),
            key = KEY,
        );
        let outpost = root.path().join("tranibor-outpost");
        std::fs::write(&outpost, script).unwrap();
        std::fs::set_permissions(&outpost, std::fs::Permissions::from_mode(0o755)).unwrap();
        let trap = root.path().join("tranibor");
        std::fs::write(&trap, format!("#!/bin/sh\ntouch '{}/TRANIBOR_WAS_STARTED'\n", root.path().display()))
            .unwrap();
        std::fs::set_permissions(&trap, std::fs::Permissions::from_mode(0o755)).unwrap();
        Self { root }
    }

    fn mode(&self) -> RunnerOnly<Retrying> {
        let sidecar = Retrying(CommandSidecar {
            tranibor: self.root.path().join("tranibor"),
            outpost: self.root.path().join("tranibor-outpost"),
        });
        RunnerOnly::new(sidecar, self.data().join("runner-only"), false).unwrap()
    }

    fn data(&self) -> PathBuf {
        self.root.path().join("data")
    }

    fn record(&self) -> String {
        std::fs::read_to_string(self.root.path().join("record")).unwrap_or_default()
    }

    fn pids(&self, name: &str) -> Vec<u32> {
        std::fs::read_to_string(self.root.path().join(name))
            .unwrap_or_default()
            .lines()
            .map(|line| line.trim().parse().unwrap())
            .collect()
    }

    /// Waits until `run` has started `count` times: `start` returns when the process is spawned, not when its script
    /// has recorded its argument vector (the script records that before it writes its pid).
    fn runners_started(&self, count: usize) {
        for _ in 0..500 {
            if self.pids("run.pids").len() >= count {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        panic!("`run` was not started {count} time(s) within five seconds");
    }

    fn set(&self, name: &str, content: &str) {
        std::fs::write(self.root.path().join(name), content).unwrap();
    }
}

fn alive(pid: u32) -> bool {
    std::process::Command::new("kill")
        .arg("-0")
        .arg(pid.to_string())
        .stderr(std::process::Stdio::null())
        .status()
        .unwrap()
        .success()
}

fn enrolled() -> Enrolled {
    Enrolled {
        instance_id: "i-1".into(),
        organisation: "acme".into(),
        outpost: "acme-ada".into(),
        fingerprint: format!("SHA256:{}", "A".repeat(43)),
        control_plane: "https://door.tranibor.example.com".into(),
        door_keys: vec![KEY.into()],
        new_keys: true,
    }
}

fn target() -> Target {
    Target::parse(PLATFORM, "acme").unwrap()
}

fn everything_under(root: &Path) -> Vec<u8> {
    let mut found = Vec::new();
    for entry in std::fs::read_dir(root).unwrap() {
        let path = entry.unwrap().path();
        found.extend(path.to_string_lossy().as_bytes());
        if path.is_dir() {
            found.extend(everything_under(&path));
        } else {
            found.extend(std::fs::read(&path).unwrap_or_default());
        }
    }
    found
}

#[test]
fn an_http_address_is_refused_except_on_the_loopback() {
    assert_eq!(Target::parse("http://tranibor.example.com", "acme"), Err(Refusal::PlainHttp));
    assert_eq!(Target::parse("http://10.0.0.5:8700", "acme"), Err(Refusal::PlainHttp));
    for loopback in ["http://127.0.0.1:8700", "http://localhost:8700", "http://[::1]:8700"] {
        assert!(Target::parse(loopback, "acme").is_ok(), "{loopback}");
    }
    assert_eq!(Target::parse("https://user:pw@tranibor.example.com", "acme"), Err(Refusal::NotAnAddress));
    assert_eq!(Target::parse("ftp://tranibor.example.com", "acme"), Err(Refusal::NotAnAddress));
    assert_eq!(Target::parse("not a url", "acme"), Err(Refusal::NotAnAddress));
    // An address is reduced to its origin.
    assert_eq!(Target::parse("https://tranibor.example.com/console?x=1", "acme").unwrap().url, PLATFORM);
}

#[test]
fn the_organisation_is_a_name_and_never_an_option() {
    for bad in ["", "  ", "--json", "a b", "acme;ls", &"x".repeat(129)] {
        assert_eq!(Target::parse(PLATFORM, bad), Err(Refusal::BadOrganisation), "{bad:?}");
    }
}

#[test]
fn windows_is_refused() {
    let sidecar = CommandSidecar { tranibor: "t".into(), outpost: "o".into() };
    assert!(matches!(RunnerOnly::new(sidecar, "d".into(), true), Err(Refusal::Windows)));
}

#[test]
fn the_flow_starts_no_stack_and_no_container_engine() {
    let bench = Bench::new(PLATFORM);
    bench.set("doctor.json", r#"{"ok":true,"checks":[]}"#);
    let mut mode = bench.mode();
    let mut shown = Vec::new();
    let enrolled = mode.enrol(&target(), |pending| shown.push(pending.clone())).expect("enrolled");
    mode.write_policy(&enrolled).unwrap();
    mode.start().unwrap();
    bench.runners_started(1);
    mode.health().unwrap();
    mode.connect_claude(CANARY.to_owned()).unwrap();
    assert_eq!(mode.tick(), Tick::Running);
    mode.stop();

    assert!(!bench.root.path().join("TRANIBOR_WAS_STARTED").exists(), "the `tranibor` sidecar was started");
    let record = bench.record();
    let argv: Vec<&str> = record.lines().filter(|line| line.starts_with("ARGV ")).collect();
    assert_eq!(argv.len(), 4, "{argv:?}");
    for line in &argv {
        for word in ["docker", "compose", "podman", " local ", " up", " init"] {
            assert!(!line.contains(word), "{line}");
        }
    }
    let policy = mode.policy_path();
    assert_eq!(
        argv[0],
        format!(
            "ARGV --policy {} --state-dir {}/state personal enrol --url {PLATFORM} --org acme --json",
            policy.display(),
            policy.parent().unwrap().display()
        )
    );
    assert!(argv[1].ends_with(" run"), "{}", argv[1]);
    assert!(argv[2].ends_with(" doctor --json"), "{}", argv[2]);
    assert!(argv[3].ends_with(" personal login claude"), "{}", argv[3]);
    // The person is shown the codes, natively, with the fingerprint, before the enrolment ends.
    assert_eq!(shown.len(), 1);
    assert_eq!(shown[0].user_code, "WDJB-MJHT");
    assert_eq!(shown[0].verification_uri_complete, format!("{PLATFORM}/device?user_code=WDJB-MJHT"));
    assert_eq!(shown[0].fingerprint, format!("SHA256:{}", "A".repeat(43)));
}

#[test]
fn a_sign_in_page_that_is_not_the_platforms_is_never_opened() {
    let bench = Bench::new("https://evil.example.net");
    let mode = bench.mode();
    let mut shown = 0;
    let failure = mode.enrol(&target(), |_| shown += 1).unwrap_err();
    assert_eq!(failure, Failure::ForeignAddress);
    assert_eq!(shown, 0);
    assert!(!mode.policy_path().exists());
}

#[test]
fn the_policy_pins_the_keys_of_the_enrolment_output_and_nothing_else() {
    let bench = Bench::new(PLATFORM);
    let mode = bench.mode();
    let enrolled = mode.enrol(&target(), |_| {}).unwrap();
    mode.write_policy(&enrolled).unwrap();
    let written: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(mode.policy_path()).unwrap().lines().skip(1).collect::<Vec<_>>().join("\n"),
    )
    .unwrap();
    assert_eq!(written["control_plane"], "https://door.tranibor.example.com");
    assert_eq!(written["door_keys"], serde_json::json!([KEY]));
    assert_eq!(written["runs"], serde_json::json!({"enabled": true, "mode": "docker"}));
    assert_eq!(written["endpoints"], serde_json::json!({}));
    let mode_bits = std::fs::metadata(mode.policy_path().parent().unwrap()).unwrap().permissions().mode();
    assert_eq!(mode_bits & 0o077, 0, "the runner's folder is private");
}

/// The same document is read by the Python daemon's loader (`tests/desktop/test_runner_only_policy.py`).
#[test]
fn the_policy_is_the_document_the_daemon_reads() {
    let enrolled = Enrolled {
        instance_id: "i-1".into(),
        organisation: "acme".into(),
        outpost: "acme-ada".into(),
        fingerprint: format!("SHA256:{}", "A".repeat(43)),
        control_plane: "https://door.tranibor.example.com".into(),
        door_keys: vec![KEY.into()],
        new_keys: true,
    };
    let golden = std::fs::read_to_string(format!(
        "{}/tests/golden/runner_only_policy.json",
        env!("CARGO_MANIFEST_DIR")
    ))
    .unwrap();
    let audit = "/home/user/.local/share/dev.tranibor.desktop/runner-only/audit.jsonl";
    assert_eq!(
        policy_document(&enrolled, audit).unwrap(),
        serde_json::from_str::<serde_json::Value>(&golden).unwrap()
    );

    let refused = |change: &dyn Fn(&mut Enrolled)| {
        let mut other = enrolled.clone();
        change(&mut other);
        policy_document(&other, audit).is_err()
    };
    assert!(refused(&|e| e.control_plane = "http://door.example.com".into()));
    assert!(refused(&|e| e.control_plane = "https://door.example.com/path".into()));
    assert!(refused(&|e| e.control_plane = "https://u:p@door.example.com".into()));
    assert!(refused(&|e| e.door_keys = vec![]));
    assert!(refused(&|e| e.door_keys = vec![KEY.into(); 5]));
    assert!(!refused(&|e| e.door_keys = vec![KEY.into(); 4]));
    assert!(refused(&|e| e.door_keys = vec!["short".into()]));
    assert!(refused(&|e| e.door_keys = vec![format!("{}B", "A".repeat(42))]));
    assert!(policy_document(&enrolled, "relative/audit").is_err());
    let mut loopback = enrolled.clone();
    loopback.control_plane = "http://127.0.0.1:8701".into();
    assert!(policy_document(&loopback, audit).is_ok());
}

#[test]
fn the_token_is_on_standard_input_only_and_never_in_the_log_the_settings_or_the_data_directory() {
    let bench = Bench::new(PLATFORM);
    let mode = bench.mode();
    let enrolled = mode.enrol(&target(), |_| {}).unwrap();
    mode.write_policy(&enrolled).unwrap();
    mode.connect_claude(CANARY.to_owned()).unwrap();
    let record = bench.record();
    assert!(record.contains(&format!("STDIN {CANARY}")), "{record}");
    let elsewhere: Vec<_> =
        record.lines().filter(|line| !line.starts_with("STDIN ") && line.contains("CANARY")).collect();
    assert!(elsewhere.is_empty(), "{elsewhere:?}");
    let on_disk = everything_under(&bench.data());
    assert!(!on_disk.windows(6).any(|window| window == b"CANARY"), "the canary is in the data directory");
    let settings = tranibor_desktop::settings::Settings::default();
    settings.save(&bench.data().join("settings.json")).unwrap();
    assert!(!everything_under(&bench.data()).windows(6).any(|window| window == b"CANARY"));
}

#[test]
fn a_runner_that_ends_is_started_again_a_bounded_number_of_times_and_a_revoked_one_is_not() {
    let bench = Bench::new(PLATFORM);
    let mut mode = bench.mode();
    bench.set("run_exit", "1");
    mode.start().unwrap();
    let mut seen = Vec::new();
    for _ in 0..8 {
        std::thread::sleep(std::time::Duration::from_millis(150));
        seen.push(mode.tick());
        if seen.last() == Some(&Tick::GaveUp) {
            break;
        }
    }
    assert_eq!(seen.last(), Some(&Tick::GaveUp), "{seen:?}");
    assert_eq!(seen.iter().filter(|tick| **tick == Tick::Restarted).count(), 3, "{seen:?}");
    let runs =
        bench.record().lines().filter(|line| line.starts_with("ARGV") && line.ends_with(" run")).count();
    assert_eq!(runs, 4);
    mode.retry();

    let bench = Bench::new(PLATFORM);
    let mut mode = bench.mode();
    bench.set("run_exit", "4");
    mode.start().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    assert_eq!(mode.tick(), Tick::Revoked);
    assert_eq!(mode.tick(), Tick::Revoked);
    let runs = bench.record().lines().filter(|line| line.ends_with(" run")).count();
    assert_eq!(runs, 1, "a revoked runner is not started again");
}

#[test]
fn claude_is_connected_when_the_doctor_says_its_check_is_ok() {
    let check = |status: &str| {
        format!(
            r#"{{"ok":true,"checks":[{{"name":"policy","status":"ok","detail":"d","hint":""}},{{"name":"subscription anthropic","status":"{status}","detail":"d","hint":""}}]}}"#
        )
    };
    assert_eq!(health_of(&check("ok")).unwrap().claude, Claude::Connected);
    assert_eq!(health_of(&check("skipped")).unwrap().claude, Claude::NotConnected);
    let broken = health_of(&check("failed")).unwrap();
    assert_eq!(broken.claude, Claude::Broken);
    assert_eq!(broken.problems, vec!["subscription anthropic: d".to_owned()]);
    assert!(matches!(health_of("not json"), Err(Failure::Unreadable(_))));
}

#[test]
fn the_codes_reach_the_person_while_the_approval_is_still_outstanding() {
    let bench = Bench::new(PLATFORM);
    bench.set("gate", "");
    let mode = bench.mode();
    let go = bench.root.path().join("go");
    let mut shown = 0;
    // The fake outpost prints `enrolled` only once `go` exists, and gives up (exit 9) after five seconds without it.
    // `go` is made by the callback of the first code: a `pending` read after the wait would never get there.
    let result = mode.enrol(&target(), |_| {
        shown += 1;
        assert!(!go.exists());
        std::fs::write(&go, "").unwrap();
    });
    assert_eq!(shown, 1);
    assert!(result.is_ok(), "{result:?}");
}

#[test]
fn an_enrolled_line_of_a_command_that_failed_is_not_an_enrolment() {
    let bench = Bench::new(PLATFORM);
    bench.set("enrol_exit", "1");
    assert!(matches!(bench.mode().enrol(&target(), |_| {}), Err(Failure::NotEnrolled(_))));
}

#[test]
fn a_line_outside_the_schema_is_unreadable_and_ends_the_process() {
    let bench = Bench::new(PLATFORM);
    bench.set("enrol_first", "{\"event\":\"x\"}\n");
    bench.set("hang", "");
    let failure = bench.mode().enrol(&target(), |_| {}).unwrap_err();
    assert!(matches!(failure, Failure::Unreadable(_)), "{failure:?}");
    let pid = bench.pids("enrol.pid")[0];
    assert!(!alive(pid), "the sidecar was left running");
}

#[test]
fn a_verification_address_alone_on_another_origin_is_never_opened_and_the_process_ends() {
    let bench = Bench::with("https://evil.example.net", PLATFORM);
    bench.set("hang", "");
    let mut shown = 0;
    let failure = bench.mode().enrol(&target(), |_| shown += 1).unwrap_err();
    assert_eq!(failure, Failure::ForeignAddress);
    assert_eq!(shown, 0);
    assert!(!alive(bench.pids("enrol.pid")[0]), "the sidecar was left running");
}

#[test]
fn quit_during_the_wait_ends_the_enrolment_without_the_mode() {
    let bench = Bench::new(PLATFORM);
    bench.set("gate", "");
    let mode = bench.mode();
    let handle = mode.enrol_handle();
    let begun = std::time::Instant::now();
    let result = mode.enrol(&target(), |_| handle.stop());
    // The fake gives up after five seconds on its own: ending sooner is the handle's doing.
    assert!(begun.elapsed() < std::time::Duration::from_secs(3), "{:?}", begun.elapsed());
    assert!(matches!(result, Err(Failure::NotEnrolled(_))), "{result:?}");
    assert!(!alive(bench.pids("enrol.pid")[0]));
    assert!(!bench.root.path().join("go").exists());
}

#[test]
fn stopping_ends_the_runner_and_starting_twice_starts_one() {
    let bench = Bench::new(PLATFORM);
    let mut mode = bench.mode();
    mode.start().unwrap();
    mode.start().unwrap();
    bench.runners_started(1);
    std::thread::sleep(std::time::Duration::from_millis(300));
    let pids = bench.pids("run.pids");
    assert_eq!(pids.len(), 1, "{pids:?}");
    assert!(alive(pids[0]));
    mode.stop();
    assert!(!alive(pids[0]), "quit left the runner behind");
    assert_eq!(mode.tick(), Tick::Idle);
}

#[test]
fn a_runner_that_stayed_up_is_given_three_new_restarts() {
    let bench = Bench::new(PLATFORM);
    let mut mode = bench.mode();
    bench.set("run_exit", "1");
    mode.start().unwrap();
    let wait = || std::thread::sleep(std::time::Duration::from_millis(300));
    wait();
    assert_eq!(mode.tick(), Tick::Restarted);
    wait();
    assert_eq!(mode.tick(), Tick::Restarted);
    wait(); // the third runner has ended by now
    std::fs::remove_file(bench.root.path().join("run_exit")).unwrap();
    assert_eq!(mode.tick(), Tick::Restarted); // the third: the new one stays up
    assert_eq!(mode.tick(), Tick::Running); // a healthy look starts the count again
    bench.set("run_end", "");
    wait();
    let mut seen = Vec::new();
    for _ in 0..6 {
        seen.push(mode.tick());
        if seen.last() == Some(&Tick::GaveUp) {
            break;
        }
        wait();
    }
    assert_eq!(seen, vec![Tick::Restarted, Tick::Restarted, Tick::Restarted, Tick::GaveUp]);
    mode.stop();
}

#[test]
fn joining_again_ends_the_old_runner_before_the_new_policy_is_in_force() {
    let bench = Bench::new(PLATFORM);
    let mut mode = bench.mode();
    mode.write_policy(&enrolled()).unwrap();
    mode.start().unwrap();
    bench.runners_started(1);
    let before = bench.pids("run.pids");
    assert_eq!(before.len(), 1);
    let mut other = enrolled();
    other.control_plane = "https://door.other.example.com".into();
    mode.adopt(&other).unwrap();
    bench.runners_started(2);
    assert!(!alive(before[0]), "the old runner still serves the old deployment");
    let after = bench.pids("run.pids");
    assert_eq!(after.len(), 2, "{after:?}");
    assert!(alive(after[1]));
    let policy = std::fs::read_to_string(mode.policy_path()).unwrap();
    assert!(policy.contains("door.other.example.com"));
    mode.stop();
}

#[test]
fn a_second_join_is_refused_at_once_and_the_gate_opens_again() {
    let gate = Arc::new(JoinGate::default());
    let first = gate.begin().expect("the first join");
    assert!(gate.is_joining());
    assert!(gate.begin().is_none());
    drop(first);
    assert!(!gate.is_joining());
    assert!(gate.begin().is_some());
}

#[test]
fn a_claude_token_goes_to_the_runner_enrolled_here_and_waits_for_a_join() {
    assert_eq!(route_claude(true, true), Route::Wait);
    assert_eq!(route_claude(true, false), Route::Wait);
    assert_eq!(route_claude(false, true), Route::Runner);
    assert_eq!(route_claude(false, false), Route::Local);
}
