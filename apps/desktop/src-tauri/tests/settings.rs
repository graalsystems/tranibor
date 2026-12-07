use tranibor_desktop::settings::Settings;

#[test]
fn the_stack_is_left_running_by_default_and_the_choice_is_kept() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("app").join("settings.json");
    assert!(!Settings::load(&path).stop_stack_on_quit);
    Settings { stop_stack_on_quit: true }.save(&path).unwrap();
    assert!(Settings::load(&path).stop_stack_on_quit);
}

#[test]
fn a_damaged_file_is_the_defaults_and_holds_no_token_field() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("settings.json");
    std::fs::write(&path, "{ not json").unwrap();
    assert_eq!(Settings::load(&path), Settings::default());
    std::fs::write(&path, r#"{"token": "x"}"#).unwrap();
    assert_eq!(Settings::load(&path), Settings::default(), "an unknown field is refused, not kept");
}
