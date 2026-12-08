"""Entrypoint module for the idat_sync GUI application."""

import functools

from platformdirs import user_data_path

from idat_sync.bootstrap import (
    configure_logging,
    create_auth_service,
    create_sync_service,
)
from idat_sync.config import load_config
from idat_sync.ui.app import AppOptions, MainApp
from idat_sync.ui.platform import NativePlatformHost


def main() -> None:
    """Load configuration, initialize logging, and run the desktop app."""
    config = load_config(user_data_path("idat-sync", appauthor=False))
    configure_logging(config.log_file)
    app = MainApp(
        auth=create_auth_service(config),
        sync_service_factory=functools.partial(create_sync_service, config=config),
        options=AppOptions(
            preferences_file=config.preferences_file,
            log_file_name=config.log_file.name,
        ),
        platform=NativePlatformHost(),
    )
    app.run()


if __name__ == "__main__":
    main()
