//! The label guard of the commands: the console window, which has no capability, is also refused by the commands.

use tranibor_desktop::guard::{one_of_own_windows, own_window};

#[test]
fn a_command_answers_only_to_its_own_window() {
    assert!(own_window("welcome", "welcome").is_ok());
    assert!(own_window("connect-claude", "welcome").is_err());
    for other in ["console", "", "Welcome", "welcome ", "main"] {
        assert!(own_window(other, "welcome").is_err(), "{other:?}");
    }
}

#[test]
fn the_console_window_is_refused_by_every_command() {
    assert!(one_of_own_windows("console", &["welcome", "connect-claude"]).is_err());
    assert!(one_of_own_windows("welcome", &["welcome", "connect-claude"]).is_ok());
    assert!(one_of_own_windows("connect-claude", &["welcome", "connect-claude"]).is_ok());
}
