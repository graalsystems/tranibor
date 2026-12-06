//! ADR 0243 section 9: the updater trusts a manifest only when it carries a signature of the updater's own key,
//! installs only an artifact whose signature verifies, offers nothing older than what migrated the person's
//! data, and installs only on the person's gesture. The keys are made here; nothing in this file is a secret.

use std::io::Cursor;

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use minisign::KeyPair;
use tranibor_desktop::updater::{approve, check, migrated_by, verify_artifact, Refusal, Verdict};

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
