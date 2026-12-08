# Spec Delta

## MODIFIED Requirements

### Requirement: Startup theme injection and folder picker initial directory

`load_ui_html(initial_state: Mapping[str, Any], *, platform: PlatformHost | None = None) -> str` in `src/idat_sync/ui/app.py` SHALL read `"theme"` and `"locale"` from `initial_state`, inject `data-theme="{resolved_theme}"` onto `<html>` when persisted theme or `platform.system_theme()` is `"light"` or `"dark"` (persisted theme overriding system theme), and resolve `locale` via `platform.system_locale()` (OS locale on desktop, `Locale.getDefault()` on Android, defaulting to `"en"`) when unset to set `<html lang="{resolved_locale}">` and select the matching pre-rendered fragment. `MainApp.run()` SHALL pass `self.get_state()` and `platform=self._deps.platform` to `load_ui_html`. Desktop `MainApp.pick_folder()` SHALL pass `directory=self.sync_folder` to `create_file_dialog` when `self.sync_folder` exists as a directory, else `str(Path.home())`. Verified at `load_ui_html`, `PlatformHost`, and `MainApp` (`tests/test_auth.py`).

#### Scenario: Persisted theme overrides Android system theme in load_ui_html
- **WHEN** `load_ui_html({"view": "login", "theme": "light"}, platform=dark_platform)` is called while Android night mode is dark
- **THEN** the returned HTML opens with `<html` containing `data-theme="light"` rather than `"dark"`

#### Scenario: Unset locale resolves via PlatformHost.system_locale for startup HTML
- **WHEN** `load_ui_html({"view": "login", "locale": ""}, platform=es_platform)` is called where `platform.system_locale()` returns `"es"`, versus a platform with an unsupported or unknown system locale
- **THEN** the Spanish platform produces `lang="es"` with the Spanish pre-rendered fragment, while an unsupported or unknown system locale defaults to `lang="en"` with the English fragment, and a persisted `"en"` or `"es"` in `initial_state` overrides `platform.system_locale()`

#### Scenario: Desktop folder picker opens at saved sync_folder when it exists
- **WHEN** `app.sync_folder` points to an existing directory and `app.pick_folder()` runs on desktop
- **THEN** `window.create_file_dialog` receives `directory=app.sync_folder`; when unset or missing on disk, it receives `str(Path.home())`
