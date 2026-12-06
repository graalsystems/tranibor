//! What the updater trusts (ADR 0243 section 9). Tauri's updater plugin downloads and installs; this module decides
//! whether it may, with no window library, so the tests run anywhere:
//!
//! - the manifest is read only after its signature verifies against the updater's own Ed25519 key (minisign, the
//!   format of `tauri signer`), which is held apart from the operating systems' certificates;
//! - an artifact is installed only when its own signature verifies against the same key;
//! - nothing older than the release that last migrated the person's data is offered: an update changes the CLI, so
//!   the stack's version, and an older stack cannot read what a newer one wrote (`tranibor local up` refuses it);
//! - an offer installs nothing by itself: [`approve`] is the one way to an [`Approved`] update, and it takes the
//!   person's answer.
//!
//! The public key is what `tauri.conf.json` holds in `plugins.updater.pubkey`: the base64 of the `.pub` file, as is
//! each signature the manifest and `latest.json.sig` carry.

use std::path::Path;

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use minisign_verify::{PublicKey, Signature};
use semver::Version;
use serde::Deserialize;

/// The file `tranibor local up` writes in the data directory once a release's stack is healthy.
pub const MIGRATED_BY: &str = "migrated-by";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// The build holds no usable public key: it updates nothing.
    PublicKey,
    /// The manifest carries no signature, or one that does not verify against the updater's key.
    ManifestSignature,
    /// The artifact's own signature does not verify.
    ArtifactSignature,
    /// Signed, but not a manifest this app understands.
    Malformed,
    NoInstallerForThisSystem,
    /// Signed, but the installer would be fetched in the clear.
    InsecureAddress,
    /// The offer is older than the release that migrated the data.
    Downgrade {
        migrated: String,
        offered: String,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Offer {
    pub version: Version,
    pub notes: Option<String>,
    pub url: String,
    pub signature: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Verdict {
    UpToDate,
    Available(Offer),
}

#[derive(Deserialize)]
struct Manifest {
    version: String,
    notes: Option<String>,
    platforms: std::collections::BTreeMap<String, Platform>,
}

#[derive(Deserialize)]
struct Platform {
    signature: String,
    url: String,
}

fn public_key(encoded: &str) -> Result<PublicKey, Refusal> {
    let text = STANDARD.decode(encoded.trim()).map_err(|_| Refusal::PublicKey)?;
    let text = String::from_utf8(text).map_err(|_| Refusal::PublicKey)?;
    PublicKey::decode(&text).map_err(|_| Refusal::PublicKey)
}

fn verifies(key: &PublicKey, bytes: &[u8], encoded_signature: &str) -> bool {
    let Ok(text) = STANDARD.decode(encoded_signature.trim()) else { return false };
    let Ok(text) = String::from_utf8(text) else { return false };
    let Ok(signature) = Signature::decode(&text) else { return false };
    key.verify(bytes, &signature, true).is_ok()
}

/// Whether a manifest offers an update to `installed` on `platform` (`linux-x86_64`, `darwin-aarch64`, ...).
/// `migrated` is the release that last migrated the data directory ([`migrated_by`]).
pub fn check(
    manifest: &[u8],
    manifest_signature: &str,
    public_key_b64: &str,
    installed: &str,
    platform: &str,
    migrated: Option<&str>,
) -> Result<Verdict, Refusal> {
    let key = public_key(public_key_b64)?;
    // Nothing of the manifest is read before its signature verifies.
    if !verifies(&key, manifest, manifest_signature) {
        return Err(Refusal::ManifestSignature);
    }
    let manifest: Manifest = serde_json::from_slice(manifest).map_err(|_| Refusal::Malformed)?;
    let offered = Version::parse(&manifest.version).map_err(|_| Refusal::Malformed)?;
    let installed = Version::parse(installed).map_err(|_| Refusal::Malformed)?;
    if offered <= installed {
        return Ok(Verdict::UpToDate);
    }
    if let Some(migrated) = migrated.and_then(|text| Version::parse(text).ok()) {
        if offered < migrated {
            return Err(Refusal::Downgrade { migrated: migrated.to_string(), offered: offered.to_string() });
        }
    }
    let installer = manifest.platforms.get(platform).ok_or(Refusal::NoInstallerForThisSystem)?;
    if !installer.url.starts_with("https://") {
        return Err(Refusal::InsecureAddress);
    }
    Ok(Verdict::Available(Offer {
        version: offered,
        notes: manifest.notes,
        url: installer.url.clone(),
        signature: installer.signature.clone(),
    }))
}

/// The downloaded installer is the one the offer's signature covers, made by the updater's key.
pub fn verify_artifact(bytes: &[u8], offer: &Offer, public_key_b64: &str) -> Result<(), Refusal> {
    let key = public_key(public_key_b64)?;
    if verifies(&key, bytes, &offer.signature) {
        Ok(())
    } else {
        Err(Refusal::ArtifactSignature)
    }
}

/// An offer the person said yes to. It cannot be built any other way.
#[derive(Debug)]
pub struct Approved(Offer);

impl Approved {
    pub fn offer(&self) -> &Offer {
        &self.0
    }
}

/// The person's answer to an offer; without a yes there is nothing to install.
pub fn approve(offer: &Offer, person_said_yes: bool) -> Option<Approved> {
    person_said_yes.then(|| Approved(offer.clone()))
}

/// The release that last migrated the data directory, as `tranibor local up` recorded it; None when it never
/// ran or the file is not a version (the CLI's own refusal still holds then).
pub fn migrated_by(data_directory: &Path) -> Option<String> {
    let text = std::fs::read_to_string(data_directory.join(MIGRATED_BY)).ok()?;
    let text = text.trim();
    Version::parse(text).ok().map(|_| text.to_owned())
}
