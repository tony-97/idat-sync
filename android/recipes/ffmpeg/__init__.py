"""Local p4a ffmpeg recipe that restores --disable-everything dropped upstream."""

from __future__ import annotations

import importlib
import importlib.util
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

_EXTRA_CONFIGURE_FLAGS = (
    "--enable-demuxer=ffmetadata,matroska",
    "--enable-muxer=ffmetadata,matroska",
    "--enable-bsf=aac_adtstoasc",
)


def patch_configure_args(args: tuple[object, ...]) -> tuple[object, ...]:
    """Ensure --disable-everything comes first and keep yt-dlp remux flags."""
    prefix: tuple[object, ...] = (
        () if "--disable-everything" in args else ("--disable-everything",)
    )
    extras = tuple(flag for flag in _EXTRA_CONFIGURE_FLAGS if flag not in args)
    return (*prefix, *args, *extras)


def _is_configure_command(command: object) -> bool:
    """Return whether an sh.Command points to FFmpeg's ./configure script."""
    raw_path = getattr(command, "_path", str(command))
    return Path(os.fsdecode(raw_path)).name == "configure"


def _load_upstream_ffmpeg() -> ModuleType | None:
    """Load python-for-android's built-in ffmpeg recipe when running under p4a."""
    if importlib.util.find_spec("pythonforandroid") is None:
        return None
    p4a = importlib.import_module("pythonforandroid")
    p4a_file = getattr(p4a, "__file__", None)
    if p4a_file is None:
        return None
    upstream_path = (
        Path(p4a_file).resolve().parent / "recipes" / "ffmpeg" / "__init__.py"
    )
    spec = importlib.util.spec_from_file_location("_p4a_upstream_ffmpeg", upstream_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_upstream = _load_upstream_ffmpeg()

if _upstream is not None:

    class FFMpegRecipe(_upstream.FFMpegRecipe):
        """Wrap upstream FFMpegRecipe to fix its overwritten --disable-everything."""

        def get_recipe_dir(self) -> str:
            """Point to upstream's recipe dir so its patches/ are applied."""
            return str(Path(self.ctx.root_dir) / "recipes" / self.name)

        def build_arch(self, arch: object) -> None:
            """Intercept ./configure to restore --disable-everything."""
            orig_shprint = _upstream.shprint

            def _wrapped_shprint(
                command: object, *args: object, **kwargs: object
            ) -> object:
                if _is_configure_command(command):
                    args = patch_configure_args(args)
                return orig_shprint(command, *args, **kwargs)

            _upstream.shprint = _wrapped_shprint
            try:
                super().build_arch(arch)
            finally:
                _upstream.shprint = orig_shprint

    recipe = FFMpegRecipe()
