//! ADR 0243 section 9: the updater trusts a manifest only when it carries a signature of the updater's own key,
//! installs only an artifact whose signature verifies, offers nothing older than what migrated the person's
//! data, and installs only on the person's gesture. The keys are made here; nothing in this file is a secret.

use std::io::Cursor;

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use minisign::KeyPair;
use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::path::Path;

use tranibor_desktop::updater::{
    approve, check, default_data_directory, install, is_the_verified_offer, look, migrated_by,
    verify_artifact, Failure, Found, Installer, Offer, Refusal, Source, Verdict,
};

const ARTIFACT: &[u8] = b"the bytes of an installer";

struct Key {
    public: String,
    secret: minisign::SecretKey,
    pair_public: minisign::PublicKey,
}

fn key() -> Key {
    let pair = KeyPair::generate_unencrypted_keypair().unwrap();
    Key {
        public: STANDARD.encode(pair.pk.to_box().unwrap().to_string()),
        secret: pair.sk,
        pair_public: pair.pk,
    }
}

/// What `tauri signer sign` writes: the base64 of the minisign signature file.
fn sign(key: &Key, bytes: &[u8]) -> String {
    let signed =
        minisign::sign(Some(&key.pair_public), &key.secret, Cursor::new(bytes), Some("tranibor"), None)
            .unwrap();
    STANDARD.encode(signed.to_string())
}

fn manifest(version: &str, signature: &str) -> String {
    format!(
        r#"{{"version":"{version}","notes":"fixes","pub_date":"2026-12-06T10:00:00Z","platforms":{{
            "linux-x86_64":{{"signature":"{signature}","url":"https://github.com/tranibor/releases/download/v{version}/Tranibor.AppImage"}},
            "darwin-aarch64":{{"signature":"{signature}","url":"https://github.com/tranibor/releases/download/v{version}/Tranibor.app.tar.gz"}}}}}}"#
    )
}

fn offered(key: &Key, installed: &str, migrated: Option<&str>) -> Result<Verdict, Refusal> {
    let text = manifest("1.4.0", &sign(key, ARTIFACT));
    check(text.as_bytes(), &sign(key, text.as_bytes()), &key.public, installed, "linux-x86_64", migrated)
}

#[test]
fn a_manifest_signed_by_the_updaters_key_offers_a_newer_version() {
    let key = key();
    match offered(&key, "1.3.0", None).unwrap() {
        Verdict::Available(offer) => {
            assert_eq!(offer.version.to_string(), "1.4.0");
            assert!(offer.url.ends_with("Tranibor.AppImage"));
        }
        other => panic!("{other:?}"),
    }
    assert_eq!(offered(&key, "1.4.0", None).unwrap(), Verdict::UpToDate, "the same version is no update");
    assert_eq!(offered(&key, "1.5.0", None).unwrap(), Verdict::UpToDate, "an older offer is never an update");
}

#[test]
fn a_manifest_signed_by_another_key_is_refused() {
    let (ours, theirs) = (key(), key());
    let text = manifest("1.4.0", &sign(&theirs, ARTIFACT));
    let wrong =
        check(text.as_bytes(), &sign(&theirs, text.as_bytes()), &ours.public, "1.3.0", "linux-x86_64", None);
    assert_eq!(wrong.unwrap_err(), Refusal::ManifestSignature);
}

#[test]
fn a_tampered_manifest_is_refused_before_it_is_read() {
    let key = key();
    let text = manifest("1.4.0", &sign(&key, ARTIFACT));
    let signature = sign(&key, text.as_bytes());
    // The address of the installer is changed after the manifest was signed.
    let tampered = text.replace("github.com/tranibor", "evil.example/tranibor");
    let done = check(tampered.as_bytes(), &signature, &key.public, "1.3.0", "linux-x86_64", None);
    assert_eq!(done.unwrap_err(), Refusal::ManifestSignature);
    // A version raised to push an update is the same.
    let raised = text.replace("1.4.0", "9.9.9");
    let done = check(raised.as_bytes(), &signature, &key.public, "1.3.0", "linux-x86_64", None);
    assert_eq!(done.unwrap_err(), Refusal::ManifestSignature);
}

#[test]
fn no_signature_or_a_signature_that_is_not_one_is_refused() {
    let key = key();
    let text = manifest("1.4.0", &sign(&key, ARTIFACT));
    for signature in ["", "not base64 !!", &STANDARD.encode("not a minisign file")] {
        let done = check(text.as_bytes(), signature, &key.public, "1.3.0", "linux-x86_64", None);
        assert_eq!(done.unwrap_err(), Refusal::ManifestSignature, "{signature:?}");
    }
    let done =
        check(text.as_bytes(), &sign(&key, text.as_bytes()), "not a key", "1.3.0", "linux-x86_64", None);
    assert_eq!(done.unwrap_err(), Refusal::PublicKey, "a build without a valid public key updates nothing");
}

#[test]
fn an_artifact_whose_signature_does_not_verify_is_not_installed() {
    let key = key();
    let Verdict::Available(offer) = offered(&key, "1.3.0", None).unwrap() else { panic!("an offer") };
    assert_eq!(verify_artifact(ARTIFACT, &offer, &key.public), Ok(()));
    assert_eq!(verify_artifact(b"other bytes", &offer, &key.public).unwrap_err(), Refusal::ArtifactSignature);
    let other = self::key();
    assert_eq!(verify_artifact(ARTIFACT, &offer, &other.public).unwrap_err(), Refusal::ArtifactSignature);
}

#[test]
fn nothing_is_offered_older_than_what_migrated_the_data() {
    let key = key();
    // Installed 1.2.0 by hand while a newer stack (1.5.0) migrated the data: 1.4.0 would start an older stack.
    let done = offered(&key, "1.2.0", Some("1.5.0"));
    assert_eq!(done.unwrap_err(), Refusal::Downgrade { migrated: "1.5.0".into(), offered: "1.4.0".into() });
    assert!(matches!(offered(&key, "1.2.0", Some("1.4.0")).unwrap(), Verdict::Available(_)), "equal is fine");
    assert!(matches!(offered(&key, "1.2.0", Some("1.2.0")).unwrap(), Verdict::Available(_)));
}

#[test]
fn the_record_of_the_data_directory_is_read_as_the_cli_wrote_it() {
    let directory = tempfile::tempdir().unwrap();
    assert_eq!(migrated_by(directory.path()), None, "never started");
    std::fs::write(directory.path().join("migrated-by"), "1.10.0\n").unwrap();
    assert_eq!(migrated_by(directory.path()).as_deref(), Some("1.10.0"));
    std::fs::write(directory.path().join("migrated-by"), "garbage").unwrap();
    assert_eq!(migrated_by(directory.path()), None, "an unreadable record forbids nothing the CLI will not");
    // 1.10.0 is newer than 1.9.0 (numeric order), so an offer of 1.9.0 over it is a downgrade.
    let key = key();
    let text = manifest("1.9.0", &sign(&key, ARTIFACT));
    let done = check(
        text.as_bytes(),
        &sign(&key, text.as_bytes()),
        &key.public,
        "1.0.0",
        "linux-x86_64",
        Some("1.10.0"),
    );
    assert!(matches!(done, Err(Refusal::Downgrade { .. })));
}

#[test]
fn a_platform_the_manifest_does_not_name_and_an_insecure_address_are_refused() {
    let key = key();
    let text = manifest("1.4.0", &sign(&key, ARTIFACT));
    let signature = sign(&key, text.as_bytes());
    let done = check(text.as_bytes(), &signature, &key.public, "1.3.0", "windows-x86_64", None);
    assert_eq!(done.unwrap_err(), Refusal::NoInstallerForThisSystem);
    let plain = manifest("1.4.0", &sign(&key, ARTIFACT)).replace("https://github.com", "http://github.com");
    let done =
        check(plain.as_bytes(), &sign(&key, plain.as_bytes()), &key.public, "1.3.0", "linux-x86_64", None);
    assert_eq!(
        done.unwrap_err(),
        Refusal::InsecureAddress,
        "a validly signed manifest still names https only"
    );
    let broken = "{ not json";
    let done =
        check(broken.as_bytes(), &sign(&key, broken.as_bytes()), &key.public, "1.3.0", "linux-x86_64", None);
    assert_eq!(done.unwrap_err(), Refusal::Malformed);
}

#[test]
fn an_update_is_installed_only_on_the_persons_gesture() {
    let key = key();
    let Verdict::Available(offer) = offered(&key, "1.3.0", None).unwrap() else { panic!("an offer") };
    assert!(approve(&offer, false).is_none(), "an offer alone installs nothing");
    let approved = approve(&offer, true).expect("the person said yes");
    assert_eq!(approved.offer().version, offer.version);
}

// ── The path the app takes (`look` and `install`, which `main.rs` calls and nothing else) ──

const ENDPOINT: &str = "https://github.com/example/tranibor/releases/latest/download/latest.json";

struct Net(BTreeMap<String, Vec<u8>>);

impl Source for Net {
    fn get(&self, url: &str) -> Result<Vec<u8>, String> {
        self.0.get(url).cloned().ok_or_else(|| format!("no answer from {url}"))
    }
}

/// A release's two files, as the workflow publishes them: `latest.json` and `latest.json.sig`.
fn published(key: &Key, version: &str) -> Net {
    let text = manifest(version, &sign(key, ARTIFACT));
    let signature = sign(key, text.as_bytes());
    Net(BTreeMap::from([
        (ENDPOINT.to_owned(), text.into_bytes()),
        (format!("{ENDPOINT}.sig"), signature.into_bytes()),
    ]))
}

struct Plugin {
    bytes: Vec<u8>,
    downloaded: Cell<u32>,
    installed: RefCell<Vec<Vec<u8>>>,
}

impl Plugin {
    fn serving(bytes: &[u8]) -> Self {
        Plugin { bytes: bytes.to_vec(), downloaded: Cell::new(0), installed: RefCell::new(vec![]) }
    }
}

impl Installer for Plugin {
    fn download(&self, _: &Offer) -> Result<Vec<u8>, String> {
        self.downloaded.set(self.downloaded.get() + 1);
        Ok(self.bytes.clone())
    }
    fn install(&self, installer: Vec<u8>) -> Result<(), String> {
        self.installed.borrow_mut().push(installer);
        Ok(())
    }
}

fn looked(net: &Net, key: &Key, directory: &Path) -> Result<Verdict, Failure> {
    look(net, ENDPOINT, &key.public, "1.3.0", "linux-x86_64", directory)
}

#[test]
fn looking_for_an_update_refuses_a_downgrade_past_the_data_directorys_record() {
    let key = key();
    let directory = tempfile::tempdir().unwrap();
    let net = published(&key, "1.4.0");
    assert!(matches!(looked(&net, &key, directory.path()).unwrap(), Verdict::Available(_)));
    std::fs::write(directory.path().join("migrated-by"), "1.5.0\n").unwrap();
    assert_eq!(
        looked(&net, &key, directory.path()).unwrap_err(),
        Failure::Refused(Refusal::Downgrade { migrated: "1.5.0".into(), offered: "1.4.0".into() }),
        "the record is read from the data directory by the path the app takes"
    );
}

#[test]
fn looking_for_an_update_reads_nothing_unsigned_or_signed_by_another_key_or_in_the_clear() {
    let (key, other) = (key(), key());
    let directory = tempfile::tempdir().unwrap();
    let mut net = published(&key, "1.4.0");
    assert_eq!(
        looked(&net, &other, directory.path()).unwrap_err(),
        Failure::Refused(Refusal::ManifestSignature),
        "a manifest of another key"
    );
    net.0.insert(format!("{ENDPOINT}.sig"), b"not a signature".to_vec());
    assert_eq!(
        looked(&net, &key, directory.path()).unwrap_err(),
        Failure::Refused(Refusal::ManifestSignature)
    );
    net.0.remove(&format!("{ENDPOINT}.sig"));
    assert!(matches!(looked(&net, &key, directory.path()).unwrap_err(), Failure::Unreachable(_)), "unsigned");
    let plain = ENDPOINT.replace("https://", "http://");
    let done = look(&net, &plain, &key.public, "1.3.0", "linux-x86_64", directory.path());
    assert_eq!(done.unwrap_err(), Failure::Refused(Refusal::InsecureAddress));
    assert!(look(&net, ENDPOINT, "", "1.3.0", "linux-x86_64", directory.path()).is_err(), "no key");
}

#[test]
fn nothing_is_downloaded_without_a_yes_and_nothing_unverified_reaches_the_installer() {
    let key = key();
    let directory = tempfile::tempdir().unwrap();
    let Verdict::Available(offer) = looked(&published(&key, "1.4.0"), &key, directory.path()).unwrap() else {
        panic!("an offer")
    };
    let plugin = Plugin::serving(ARTIFACT);
    assert_eq!(install(&plugin, &offer, false, &key.public).unwrap_err(), Failure::NotApproved);
    assert_eq!(plugin.downloaded.get(), 0, "no yes, no download");
    let tampered = Plugin::serving(b"an installer somebody swapped");
    assert_eq!(
        install(&tampered, &offer, true, &key.public).unwrap_err(),
        Failure::Refused(Refusal::ArtifactSignature)
    );
    assert!(tampered.installed.borrow().is_empty(), "bytes that do not verify are never installed");
    install(&plugin, &offer, true, &key.public).unwrap();
    assert_eq!(*plugin.installed.borrow(), vec![ARTIFACT.to_vec()]);
}

#[test]
fn build_metadata_takes_no_part_in_the_order() {
    let key = key();
    let text = manifest("1.4.0+build.7", &sign(&key, ARTIFACT));
    let signature = sign(&key, text.as_bytes());
    let same = check(text.as_bytes(), &signature, &key.public, "1.4.0+build.9", "linux-x86_64", None);
    assert_eq!(same.unwrap(), Verdict::UpToDate, "1.4.0+a and 1.4.0+b are the same release");
    let migrated =
        check(text.as_bytes(), &signature, &key.public, "1.0.0", "linux-x86_64", Some("1.4.0+other"));
    assert!(matches!(migrated.unwrap(), Verdict::Available(_)), "equal to the record, whatever the build");
}

#[test]
fn the_plugins_own_fetch_must_be_the_verified_offer() {
    let key = key();
    let Verdict::Available(offer) = offered(&key, "1.3.0", None).unwrap() else { panic!("an offer") };
    let (version, signature, url) = (offer.version.to_string(), offer.signature.clone(), offer.url.clone());
    let same = Found { version: &version, signature: &signature, url: &url };
    assert!(is_the_verified_offer(&offer, &same));
    let other = |version: &str, signature: &str, url: &str| {
        is_the_verified_offer(&offer, &Found { version, signature, url })
    };
    assert!(!other("1.4.1", &signature, &url), "another version");
    assert!(!other(&version, "another signature", &url), "another signature");
    assert!(!other(&version, &signature, "https://example.com/Tranibor.AppImage"), "another address");
}

/// `main.rs` cannot be built where the WebView libraries are missing, so the wiring is held by its text: the
/// app looks and installs only through `updater::look` and `updater::install`, which the tests above exercise.
#[test]
fn the_app_reaches_the_plugin_only_through_the_checks_above() {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/main.rs")).unwrap();
    assert!(text.contains("tauri_plugin_updater::Builder"), "the plugin is registered");
    assert!(text.contains("updater::look("), "the manifest is fetched and verified by look");
    assert!(text.contains("updater::install("), "the installer is reached through install");
    let calls: Vec<&str> =
        text.lines().filter(|l| l.contains(".install(") || l.contains(".download(")).collect();
    assert_eq!(calls.len(), 2, "one download and one install, both inside the Installer impl: {calls:?}");
    assert!(!text.contains("download_and_install"), "the plugin's one-step path skips the Rust verdict");
    let config =
        std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/capabilities/default.json")).unwrap();
    assert!(!config.contains("updater"), "no window may call the plugin: the tray's gesture is the only way");
}

#[test]
fn the_data_directory_is_the_one_the_cli_defaults_to() {
    let environment = |pairs: &'static [(&'static str, &'static str)]| {
        move |name: &str| pairs.iter().find(|(key, _)| *key == name).map(|(_, value)| (*value).to_owned())
    };
    // Compared as paths, not as text: a path joined on Windows is spelled with backslashes, and `Path` equality
    // compares components, which is what the CLI's `default_data_dir` agrees on.
    let at = |pairs, os| default_data_directory(&environment(pairs), os);
    let is = |path: &str| Some(std::path::PathBuf::from(path));
    assert_eq!(at(&[("TRANIBOR_DATA_DIR", "/srv/t"), ("HOME", "/h")], "linux"), is("/srv/t"));
    assert_eq!(at(&[("HOME", "/h")], "linux"), is("/h/.local/share/tranibor"));
    assert_eq!(at(&[("XDG_DATA_HOME", "/x"), ("HOME", "/h")], "linux"), is("/x/tranibor"));
    assert_eq!(at(&[("HOME", "/h")], "macos"), is("/h/Library/Application Support/Tranibor"));
    assert_eq!(at(&[("LOCALAPPDATA", "C:/L")], "windows"), is("C:/L/Tranibor"));
    assert_eq!(at(&[], "linux"), None, "no home, no guess: the update is not offered");
}
