//! The few settings the app keeps (a file in its own data directory). The token is never one of them, nor any
//! address the app was asked to open.

use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, default)]
pub struct Settings {
    /// On quit the stack is stopped (`true`) or left running (`false`, the default: the person's work goes on).
    pub stop_stack_on_quit: bool,
}

impl Settings {
    /// A missing or unreadable file is the defaults: a setting must never stop the app from starting.
    pub fn load(path: &Path) -> Self {
        std::fs::read_to_string(path)
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(directory) = path.parent() {
            std::fs::create_dir_all(directory)?;
        }
        std::fs::write(path, serde_json::to_string_pretty(self).expect("settings serialise") + "\n")
    }
}
