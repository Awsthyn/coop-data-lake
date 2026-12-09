"""Shared pieces of the dashboard pages: lake location, cached reads, banner and tables."""

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

import streamlit as st

from lake.config import QualityConfig, Settings, default_settings, load_quality
from lake.dashboard import data
from lake.dashboard.demo import REPO_DIR, build_demo_lake, lake_ready
from lake.paths import LakePaths

# LAKE_DATA_DIR points the dashboard at another lake (the tests use a temporary one).
PATHS = LakePaths(Path(os.environ.get("LAKE_DATA_DIR") or REPO_DIR / "data"))
REPO_URL = "https://github.com/Awsthyn/coop-data-lake/blob/main"
BANNER = "Datos ficticios. Prototipo de portfolio. Las cooperativas y la federación no existen."
SPINNER = "Armando el lago con los archivos de las cooperativas..."
SEVERITY_LABELS = {"alta": "Alta", "media": "Media", "baja": "Baja"}
SEVERITY_COLORS = ("#9b3b3b", "#c08a2d", "#7d8b99")  # alta, media, baja: sober, not neon
LIGHTS = {"rojo": "🔴 Rojo", "amarillo": "🟡 Amarillo", "verde": "🟢 Verde"}


def banner() -> None:
    st.info(BANNER, icon=":material/info:")


@st.cache_resource(show_spinner=False)
def _build_once(data_dir: str) -> int:
    """Builds the lake in `data_dir` once per server process; returns the findings written."""
    return build_demo_lake(LakePaths(Path(data_dir))).hallazgos


def ensure_lake() -> None:
    """If data/gold does not exist yet, ingest landing, `lake build` and `lake audit`."""
    if lake_ready(PATHS):
        return
    with st.spinner(SPINNER):
        _build_once(str(PATHS.data_dir))
    st.cache_data.clear()


@st.cache_resource
def settings() -> Settings:
    return default_settings()


@st.cache_resource
def quality() -> QualityConfig:
    return load_quality()


@st.cache_data
def findings() -> list[data.Record]:
    return data.findings(PATHS)


@st.cache_data
def batches() -> list[data.Record]:
    return data.batches(PATHS)


@st.cache_data
def overview() -> list[data.CoopOverview]:
    return data.overview(PATHS, quality())


@st.cache_data
def onboarding() -> list[data.OnboardingRow]:
    return data.onboarding()


def coops() -> list[str]:
    return [o.cooperativa for o in overview()]


def coop_label(coop: str) -> str:
    names = {o.cooperativa: o.nombre for o in overview()}
    return f"{coop} · {names.get(coop, coop)}"


def grain_label(grain: object) -> str:
    """The grain's name from config/reference/granos.yaml (its code if it is not there)."""
    names = {str(k): v.nombre for k, v in settings().granos.granos.items()}
    return names.get(str(grain), str(grain))


# Streamlit's chart and table signatures mention pyarrow arrays with unknown types: these two
# wrappers are the only calls to them, so strict typing is silenced in one place each.


def table(
    rows: Sequence[dict[str, object]],
    right: Sequence[str] = (),
    height: int | Literal["auto"] = "auto",
) -> None:
    """A read-only table; `right` columns (formatted numbers) are right-aligned."""
    config = {name: st.column_config.TextColumn(name, alignment="right") for name in right}
    st.dataframe(  # pyright: ignore[reportUnknownMemberType]
        list(rows), hide_index=True, column_config=config, height=height
    )


def bar_chart(
    rows: Sequence[dict[str, object]],
    x: str,
    y: str | Sequence[str],
    color: str | Sequence[str],
    *,
    stack: bool = False,
    horizontal: bool = False,
    sort: bool = True,
    x_label: str | None = None,
    y_label: str | None = None,
    height: int | Literal["content"] = "content",
) -> None:
    """A plain bar chart with sober colors (one color, or one per series in `y`)."""
    st.bar_chart(  # pyright: ignore[reportUnknownMemberType]
        list(rows),
        x=x,
        y=y,
        color=color if isinstance(color, str) else list(color),
        stack=stack,
        horizontal=horizontal,
        sort=sort,
        x_label=x_label,
        y_label=y_label,
        height=height,
    )


def pick[T](label: str, options: Sequence[T], fmt: Callable[[T], str], key: str) -> T | None:
    """A selectbox that returns None when there is nothing to choose."""
    if not options:
        return None
    return st.selectbox(label, options, format_func=fmt, key=key)
