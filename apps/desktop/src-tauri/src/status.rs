//! `local-status.schema.json` as the app reads it. The schema is closed, so every struct refuses an unknown field:
//! a sidecar of another release that adds one is a failure shown to the person, not a guess.

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LocalStatus {
    pub cli_version: String,
    pub stack: Stack,
    pub services: Vec<Service>,
    pub runner: Runner,
    pub relay: Relay,
    pub backups: Backups,
    pub checks: Vec<Check>,
    #[serde(default)]
    pub open_url: Option<String>,
}

#[derive(Debug, Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum StackState {
    NotInitialised,
    Unavailable,
    Stopped,
    Starting,
    Running,
    Degraded,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Stack {
    pub state: StackState,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub engine: Option<String>,
    #[serde(default)]
    pub url: Option<String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Service {
    pub name: String,
    pub state: String,
    #[serde(default)]
    pub health: Option<String>,
}

#[derive(Debug, Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RunnerState {
    NotInstalled,
    NotEnrolled,
    PendingApproval,
    Stopped,
    Running,
    Disconnected,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Runner {
    pub state: RunnerState,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub providers: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Relay {
    pub enabled: bool,
    #[serde(default)]
    pub hostname: Option<String>,
    #[serde(default)]
    pub pairing: Option<Pairing>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Pairing {
    pub user_code: String,
    pub verification_uri: String,
    pub expires_at: String,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Backups {
    #[serde(default)]
    pub last: Option<String>,
    #[serde(default)]
    pub location: Option<String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Check {
    pub name: String,
    pub ok: bool,
    pub detail: String,
}

impl LocalStatus {
    pub fn parse(text: &str) -> Result<Self, String> {
        serde_json::from_str(text).map_err(|error| error.to_string())
    }
}
