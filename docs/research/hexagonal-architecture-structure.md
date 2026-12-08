# Hexagonal Architecture Folder & Module Structure: Primary-Source Research & `idat-sync` Comparison

> Research notes grounding Hexagonal Architecture (Ports & Adapters) folder/module structure in primary sources, contrasted against common textbook layouts and `idat-sync`'s actual codebase.

---

## 1. Cockburn & Garrido de Paz: What Hexagonal Architecture Actually Prescribes

### 1.1 Inside vs. Outside — Not `domain/ + application/ + infrastructure/`

- **Alistair Cockburn's original 2005 paper** ([alistair.cockburn.us/hexagonal-architecture/](https://alistair.cockburn.us/hexagonal-architecture/)) defines only **one boundary**: the **inside** (called *"the application"* or *"business logic"*) and the **outside** (actors and adapters). Notably, the word **"domain"** does not appear in the original paper.
- **Hexagonal Architecture says nothing about the internal structure of the hexagon.** As Cockburn and Juan Manuel Garrido de Paz reiterate in *Hexagonal Architecture Explained* (2024) and Garrido de Paz's guides ([jmgarridopaz.github.io/content/hexagonalarchitecture.html](https://jmgarridopaz.github.io/content/hexagonalarchitecture.html), [jmgarridopaz.github.io/content/hexagonalarchitecture-ig/intro.html](https://jmgarridopaz.github.io/content/hexagonalarchitecture-ig/intro.html)), the pattern does **not** legislate a folder structure or an internal layering scheme. Inside the hexagon you may use procedural code, transaction scripts, a service layer + domain model, DDD aggregates, or CQRS.
- **Core concepts and ownership:**
  - **Hexagon / Application (Inside):** Technology-agnostic business logic + **Ports** (interfaces/protocols *owned by the inside*, expressed in domain/business terms, e.g., Garrido de Paz's `ForDoingSomething` role-based naming).
  - **Driving (Primary / Left-side) Adapters (Outside):** Translate external triggers (HTTP, CLI, GUI actions, test harnesses) into calls on **Driver Ports**.
  - **Driven (Secondary / Right-side) Adapters (Outside):** Implement **Driven Ports** required by the hexagon (databases, filesystems, third-party APIs, notifiers, test doubles). Dependencies point inward (Dependency Inversion).
  - **Configurator / Startup (Composition Root, Outside):** Highlighted explicitly in Garrido de Paz's implementation guides and Cockburn's *Configurable Dependency* pattern, as well as Mark Seemann's canonical Composition Root definition ([blog.ploeh.dk/2011/07/28/CompositionRoot/](https://blog.ploeh.dk/2011/07/28/CompositionRoot/), [blog.ploeh.dk/2016/03/18/functional-architecture-is-ports-and-adapters/](https://blog.ploeh.dk/2016/03/18/functional-architecture-is-ports-and-adapters/)). It sits strictly on the **outside** as the single application-specific place that instantiates concrete adapters, wires them to ports, and starts driving adapters.

### 1.2 Where `domain/ + application/ports/inbound + infrastructure/adapters/inbound/gui` Actually Comes From

- That popular internet folder tree is **not** Cockburn's specification. It is a **hybrid of Hexagonal Architecture + DDD + Clean/Onion Architecture**, heavily popularized in Java/Spring by books such as Tom Hombergs' *Get Your Hands Dirty on Clean Architecture* (the *BuckPal* layout: `domain/`, `application/port/in`, `application/port/out`, `application/service`, `adapter/in/web`, `adapter/out/persistence`).
- Even Garrido de Paz's own Java reference implementations (*BlueZone*, *Discounter*) use Java-specific package-per-port layouts (`hexagon.driver.<port>`, `hexagon.driven.<port>`) specifically to exploit **Java package-private visibility and JPMS modules** — a compiler enforcement mechanism that does not exist in Python.

### 1.3 Driving vs. Driven Ports, GUI/CLI, Presentation Layer, UI State, and Push Notifications

- **Direction of initiation defines Driver vs. Driven (not "input vs. output" or "UI vs. DB"):**
  - **Driving (Primary):** The external actor *initiates* the conversation (user clicks a button in a GUI, runs a CLI command, or an automated test invokes a use case). Cockburn explicitly calls automated tests the first driving actor ([alistair.cockburn.us/hexagonal-architecture/](https://alistair.cockburn.us/hexagonal-architecture/)).
  - **Driven (Secondary):** The *application core initiates* the conversation because it needs something from the outside world (persistence, external services, browser auth, or **notifying recipients**) ([jmgarridopaz.github.io/content/hexagonalarchitecture.html](https://jmgarridopaz.github.io/content/hexagonalarchitecture.html)).
- **Push Events / Progress Notifications to a UI are Driven Ports (or pulled via iterators), not Driving Ports:**
  - When a user invokes an action via a GUI, the GUI is a **driving actor** calling a **driver port**.
  - When the application core asynchronously pushes progress updates, status changes, or domain notifications *out* to observers (including a GUI window, logger, or webhook), the recipient acts as a **driven actor**, and a callback/notifier interface is a **driven port**. Alternatively (as in `idat-sync`), the core can expose an async iterator of immutable domain/application events that the driving adapter pulls from directly.
- **"Presentation Layer" and Ephemeral UI State:**
  - In Hexagonal Architecture, there is no "presentation layer" inside the hexagon; presentation belongs entirely **outside** in the driving adapter.
  - This aligns directly with Martin Fowler's **Presentation–Domain–Data Layering** ([martinfowler.com/bliki/PresentationDomainDataLayering.html](https://martinfowler.com/bliki/PresentationDomainDataLayering.html)), **GUI Architectures** ([martinfowler.com/eaaDev/uiArchs.html](https://martinfowler.com/eaaDev/uiArchs.html)), and **Humble Object** ([martinfowler.com/bliki/HumbleObject.html](https://martinfowler.com/bliki/HumbleObject.html)):
    - **Ephemeral UI state** (`isModalOpen`, selected tab, form focus, hover/loading spinners, local filter input) belongs strictly in the UI/presentation adapter — **never** inside the hexagon.
    - **Domain/application state** (persisted business entities, sync status, business invariants) belongs inside the hexagon.
    - Keep framework-facing UI bindings "humble" (thin translation/dispatch) so business decisions remain testable without a GUI.

---

## 2. Python-Specific Primary Sources & Packaging Conventions

### 2.1 *Architecture Patterns with Python* (Cosmic Python)

Harry Percival & Bob Gregory's *Cosmic Python* ([preface](https://www.cosmicpython.com/book/preface.html), [appendix_project_structure.asciidoc](https://github.com/cosmicpython/book/blob/master/appendix_project_structure.asciidoc)) adapts Ports & Adapters + DDD idiomatically to Python with a **flat, 4-package layout plus a top-level composition root**:

```text
src/<pkg>/
├── bootstrap.py          # Composition root (DI wiring)
├── config.py             # Environment / runtime config
├── domain/               # Pure Python business logic (model.py, events.py, commands.py)
├── service_layer/        # Use cases / orchestration (services.py or handlers.py, unit_of_work.py)
├── adapters/             # Driven (secondary) adapters (repository.py, orm.py, clients...)
└── entrypoints/          # Driving (primary) adapters (cli.py, web/api, desktop bridge...)
```

Key Pythonic design decisions in Cosmic Python:

1. **`entrypoints/` vs. `adapters/` instead of `infrastructure/adapters/{inbound,outbound}/`:** Naming driving adapters `entrypoints/` and driven adapters `adapters/` eliminates two levels of nesting and immediately signals Python execution boundaries.
2. **Ports: `typing.Protocol` vs. `abc.ABC` vs. Duck Typing** ([Ch. 2](https://www.cosmicpython.com/book/chapter_02_repository.html), [PEP 544](https://peps.python.org/pep-0544/)):
   - Cosmic Python introduces `abc.ABC` for teaching, but notes that in real Python codebases teams often drop ABCs because nominal inheritance adds ceremony and goes stale if unchecked.
   - **PEP 544 (`typing.Protocol`)** gives explicit, statically type-checked port contracts (`mypy`/`pyright`) with **zero inheritance coupling** — adapters and test fakes satisfy a port structurally simply by matching its method signatures.
   - For simple single-method ports (like a notifier/event sink), a plain `Callable[...]` type alias is often cleaner than a single-method class or protocol.
3. **Composition Root (`bootstrap.py`)** ([Ch. 13](https://www.cosmicpython.com/book/chapter_13_dependency_injection.html)):
   - Centralizes all adapter construction and wiring in plain Python factory functions (`bootstrap(...)`) accepting optional overrides for fakes/test doubles.
   - Eliminates DI container magic while keeping `entrypoints/` slim.
   - Mark Seemann ([Composition Root](https://blog.ploeh.dk/2011/07/28/CompositionRoot/)) notes that each distinct OS process/entrypoint (e.g., CLI vs. Desktop GUI) can have its own composition root (or pass different options to a shared bootstrapper) wiring only the adapters that host needs.

### 2.2 Python Packaging & Module Granularity Standards

- **`src/` vs. Flat Layout** ([Python Packaging User Guide](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)):
  - **`src/` layout** (`src/<pkg>/`) is recommended when distributing packages or avoiding accidental imports of the working tree during test runs.
  - **PEP 420** ([peps.python.org/pep-0420/](https://peps.python.org/pep-0420/)) allows implicit namespace packages for split distributions, though regular internal application packages generally keep explicit `__init__.py` files for predictable tool/discovery behavior.
- **Flat is Better Than Nested** ([PEP 20](https://peps.python.org/pep-0020/)):
  - **Avoid Java's "one class per file" anti-pattern.** In Python, the **module** (`.py` file) is the primary unit of organization, not the class. Cohesive related classes, dataclasses, exceptions, and `Protocol` definitions belong together in one module (e.g., `ports.py`), rather than `application/ports/inbound/sync_port.py` containing 12 lines.
  - **Avoid single-file subdirectories** (e.g., `adapters/inbound/gui/bridge.py`). Split a module into a subpackage *only* when the file grows unwieldy or has genuinely distinct sub-concerns.

---

## 3. Desktop/WebView + SPA (e.g., `pywebview` + SolidJS/React) Hexagonal Boundaries

### 3.1 Where the WebView Bridge + SPA Sits Relative to the Python Core

In a desktop app built with a Python hexagonal backend + `pywebview` + a JS/TS SPA:

- **The entire SPA (`frontend/` at repo root) + the Python `pywebview` bridge sit strictly OUTSIDE the Python hexagon.**
- **Two clean halves of the UI boundary:**
  1. **Python Bridge (Driving Adapter + optional Driven Notification Adapter):** Exposes serializable RPC methods to `window.pywebview.api.*`, unmarshals payloads into domain/application inputs, invokes use cases, and pushes/serializes results and progress back to the WebView.
  2. **JS/TS SPA (`frontend/` as a sibling top-level directory to `src/`):** Treat the SPA as a **separate build/language boundary** (own `package.json`, bundler, TS types, frontend tests), **not** buried inside `src/<pkg>/infrastructure/adapters/inbound/gui/`. Burying a Node/Vite/SolidJS project under Python's `src/` breaks JS tooling ergonomics, bloats Python package trees, and conflates two runtimes.

### 3.2 Should a Small SPA Have Its Own Mini-Hexagonal Architecture?

- **Usually NO** for a small/medium desktop SPA backed by a Python hexagon:
  - All real business logic, persistence, and domain invariants already live in the **Python hexagon**.
  - Adding `domain/`, `application/ports/`, `usecases/`, and DTO→Entity→ViewModel mappers inside a thin SolidJS/React UI doubles boilerplate and fights reactive framework idioms (signals/stores/hooks).
- **What actually works inside a small SPA:**
  - **One thin API/Bridge client module** (e.g., `frontend/src/bridge.ts`) wrapping `window.pywebview.api.*` calls and event subscriptions behind typed TypeScript functions. UI components never touch `window.pywebview` directly, and the bridge module can be mocked in frontend tests or browser dev previews.
  - Keep **ephemeral UI state** in reactive components/stores, and keep folders flat (`components/`, `i18n/`, `bridge.ts`).
  - **Exception:** Only introduce a pure TS core/domain inside the SPA if the frontend itself owns rich, stateful client-side domain logic (e.g., an offline canvas editor or spreadsheet engine) independent of Python.

---

## 4. Concrete Structural Pitfalls & Testing Seams

| Pitfall | Why It Hurts | Pragmatic Alternative |
| :--- | :--- | :--- |
| **Java-style over-nesting** (`src/pkg/infrastructure/adapters/inbound/controllers/dtos/...`) | Violates PEP 20; creates tiny single-file directories, verbose imports, and painful navigation. | Flat 3–4 package layout (`domain/`, `application/` or `service_layer/`, `infrastructure/` or `adapters/`, `ui/` or `entrypoints/` + `bootstrap.py`). |
| **Putting SPA source under `infrastructure/adapters/inbound/gui/`** | Mixes Python and Node/JS toolchains and deepens paths unnecessarily. | Keep `frontend/` at repo root; keep only the Python WebView bridge/controllers inside `src/`. |
| **Thin pass-through driving ports** (`ISyncUseCase` + `SyncUseCaseImpl` with 1 implementation) | Pure indirection in Python when driving adapters can call service-layer classes/functions directly. | Define explicit `typing.Protocol` ports primarily for **driven (outbound) boundaries** (gateways, stores, filesystem, auth, downloaders). |
| **Scattering wiring across entrypoints** | Entrypoints duplicate construction logic and leak concrete infrastructure imports. | Single `bootstrap.py` Composition Root with constructor injection so tests swap fakes at port seams. |
| **Leaking ephemeral UI state into the core** | Forces core use cases to know about modals, tabs, spinners, or toast formatting. | Keep UI state in the SPA/UI adapter; keep core responses data-oriented and UI-agnostic. |
| **Mocking internal modules instead of testing at port seams** | Couples tests to internal implementation details; breaks on refactors. | Drive the core via its service layer with fake driven ports; test driven adapters against real I/O (temp dirs) or mocked transport; keep UI adapters "humble". |

---

## 5. How `idat-sync` Maps Today (and Real Architectural Tensions)

`idat-sync` already implements a pragmatic, flat Python Hexagonal Architecture (see `docs/adr/0001-hexagonal-ports-and-adapters.md`, `agent-os/standards/global/layer-boundaries.md`, and AST enforcement in `tests/test_architecture.py`):

```text
  frontend/src/  (SolidJS + Vite SPA -> bundled into src/idat_sync/ui/index.html)
    |-- App.tsx, components/     [ephemeral UI state + views]
    +-- bridge.ts                [thin typed seam over window.pywebview]
            |  ^
            |  |  CustomEvent (idat:state / idat:progress)
            v  |  window.pywebview.api.*
  +-------------------------------------------------------------------+
  | src/idat_sync/                                                    |
  |                                                                   |
  |   main.py ---------> ui/  (Driving Adapter / Presenters)          |
  |     |                  |-- app.py (_JsApi, MainApp, OS glue)      |
  |     |                  |-- bridge.py (WebViewBridge)              |
  |     |                  |-- login_frame.py, sync_frame.py          |
  |     |                  |-- course_tree.py, preferences.py         |
  |     |                  v                                          |
  |     +-----> bootstrap.py  (Composition Root)                      |
  |     |           |      |                                          |
  |     |           |      v                                          |
  |     |           |   application/  (Inside: Use Cases + Ports)     |
  |     |           |     |-- ports.py (Driven Protocols + Downloader)|
  |     |           |     |-- events.py (async-iterated SyncEvents)   |
  |     |           |     |-- exceptions.py (IDATSyncError hierarchy) |
  |     |           |     |-- auth_service.py, sync_service.py, ...   |
  |     |           |     v                                           |
  |     |           |   domain/  (Inside: Pure Models & Rules)        |
  |     |           |     |-- course.py, content.py, sync.py, ...     |
  |     |           |     ^                                           |
  |     |           v     |                                           |
  |     +-------> infrastructure/  (Driven Adapters + Clients)        |
  |                 |-- moodle_client.py / moodle_adapter.py          |
  |                 |-- sharepoint_client.py / sharepoint_adapter.py  |
  |                 |-- sharepoint_auth.py (interactive WebView!)     |
  |                 |-- downloaders.py, filesystem.py,                |
  |                 +-- credential_store.py, rate_limiter.py          |
  +-------------------------------------------------------------------+
```

### Where `idat-sync` Already Improves on the Textbook Diagram

| Textbook Diagram | `idat-sync` Today | Why It Works Better in Python |
| :--- | :--- | :--- |
| `infrastructure/adapters/inbound/gui/` | Top-level `src/idat_sync/ui/` + repo-root `frontend/` | Keeps Node/Vite/SolidJS out of Python `src/` and avoids 4-level nesting. |
| `application/ports/inbound/` interfaces | Direct service classes (`AuthService`, `IDATSync`) | Avoids thin pass-through wrappers with a single core implementation. |
| Outbound `NotificationPort` callback | Async iterator yielding `SyncEvent` (`application/events.py`) | Callers pull events with `async for` — natural backpressure, trivial to test, no callback wiring. |
| "GUI = always inbound" | `ui/` is driving; `infrastructure/sharepoint_auth.py` is driven | Cockburn's initiation rule: `AuthService` initiates SharePoint SSO/MFA, so the auth WebView is a driven adapter even though it renders a window. |
| Mini-hexagonal SPA | Thin `frontend/src/bridge.ts` seam + flat `components/` | Business rules already live in Python; avoids duplicating domain/use-case boilerplate in SolidJS. |

### Four Real Architectural Tensions Identified in `idat-sync`

1. **Composition Root direction:** `ui/app.py` calls `bootstrap.create_auth_service(...)` and `ui/sync_frame.py` calls `bootstrap.create_sync_service(...)` directly, rather than `main.py` / `bootstrap.py` injecting `AuthService` and a sync-service factory into `MainApp`/`SyncFrame` (strict Composition Root).
2. **Platform & Disk I/O inside `ui/`:** `ui/preferences.py` reads/writes `preferences.json` directly on disk (unlike `JsonCredentialStore` behind `CredentialStorePort`), and `ui/app.py` embeds OS/Android JNI glue (`open_path()`, `pick_folder()`, `_android_system_theme()`).
3. **Three-way GUI State split & `SyncFrame` size (749 lines):** Pure visual state lives in `frontend/src/App.tsx`, ViewModel + concurrent async task orchestration (`_refresh_tasks`, `_download_tasks`, `_scan_task`) live together in `ui/sync_frame.py`, and domain/persisted state lives in `domain/` + `application/` + `infrastructure/`.
4. **Naming symmetry:** `infrastructure/` holds driven adapters and `ui/` holds the single driving adapter. Adding a second driving adapter (e.g., CLI or headless sync) would surface whether `ui/` should sit alongside or under `entrypoints/`.

---

## 6. Primary Source Index

1. Alistair Cockburn — *Hexagonal Architecture (Ports and Adapters)* (2005): https://alistair.cockburn.us/hexagonal-architecture/
2. Juan Manuel Garrido de Paz — *Hexagonal Architecture Overview & Implementation Guide*:
   - https://jmgarridopaz.github.io/content/hexagonalarchitecture.html
   - https://jmgarridopaz.github.io/content/hexagonalarchitecture-ig/intro.html
3. Harry Percival & Bob Gregory — *Architecture Patterns with Python (Cosmic Python)*:
   - Preface: https://www.cosmicpython.com/book/preface.html
   - Ch. 2 (Repository, ABC vs. Duck Typing / Protocols): https://www.cosmicpython.com/book/chapter_02_repository.html
   - Ch. 13 (Dependency Injection & `bootstrap.py`): https://www.cosmicpython.com/book/chapter_13_dependency_injection.html
   - Appendix (Project Structure): https://github.com/cosmicpython/book/blob/master/appendix_project_structure.asciidoc
4. Mark Seemann — *Composition Root* & *Ports and Adapters*:
   - https://blog.ploeh.dk/2011/07/28/CompositionRoot/
   - https://blog.ploeh.dk/2016/03/18/functional-architecture-is-ports-and-adapters/
5. Martin Fowler — *Presentation, Domain, Data & GUI Boundaries*:
   - https://martinfowler.com/bliki/PresentationDomainDataLayering.html
   - https://martinfowler.com/bliki/HumbleObject.html
   - https://martinfowler.com/eaaDev/uiArchs.html
6. Python Official Standards & Packaging Guide:
   - PEP 20 (*The Zen of Python*): https://peps.python.org/pep-0020/
   - PEP 420 (*Implicit Namespace Packages*): https://peps.python.org/pep-0420/
   - PEP 544 (*Protocols: Structural subtyping*): https://peps.python.org/pep-0544/
   - Python Packaging User Guide (*src layout vs flat layout*): https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/

---

## 7. Deep-Dive Audit: Tightening the `ui/` Driving Edge (#1–#3)

Reading `src/idat_sync/application/{auth_service,course_repository,download_manager,sync_service}.py` confirms **the inside of the hexagon (`domain/` + `application/`) has zero boundary leaks** (pure constructor injection, zero vendor/outer imports, all filesystem I/O behind `FileSystemPort`).

Every real boundary tension sits on the **driving-adapter edge** (`main.py` <-> `bootstrap.py` <-> `ui/`):

1. **#1 Strict Composition Root (`ui/` stops importing `bootstrap.py`):**
   - Today `ui/app.py` calls `create_auth_service(self.config)` and `ui/sync_frame.py` calls `create_sync_service(self.credentials, self.config)`. `SyncFrame` only uses `SyncConfig` for `create_sync_service` and `config.log_file.name`.
   - Inject `auth: AuthService` and `sync_service_factory: Callable[[Credentials], Awaitable[IDATSync]]` (plus `preferences_file` / `log_file_name`) from `main.py` / `bootstrap.py` into `MainApp` -> `SyncFrame`.
   - Payoff: UI tests pass fakes via constructor instead of `unittest.mock.patch`, and `tests/test_architecture.py` can forbid `ui/` from importing `idat_sync.bootstrap`.
2. **#2 Raw disk check & `FileSystemError` inside `SyncFrame`:**
   - `ui/sync_frame.py` (`_check_desktop_sync_folder`, `open_file`) calls `is_android()`, `Path(path).is_dir()`, `path.is_file()`, and constructs `application.exceptions.FileSystemError` solely to reuse `error_format.py` (`fs_read_error`).
   - Because skipping the folder-existence check on Android while enforcing it on desktop is a **GUI host policy** (ADR-0009), move both checks onto a UI platform host (`ui/platform.py`) instead of leaking GUI policy into `FileSystemPort`, and stop fabricating `FileSystemError` in `ui/`.
3. **#3 Internal Cohesion of `ui/app.py` (560 lines) and `ui/sync_frame.py` (749 lines):**
   - Extracting `ui/platform.py` (`pick_folder`, `open_path`, `check_sync_folder`, `android_system_theme`, `icon_resource_name`) is a real seam that isolates all `jnius`, `os.startfile`, `subprocess.Popen`, `webview.FileDialog`, and `is_android()` calls and enables injecting a fake host in tests.
   - Extracting `_JsApi` into `ui/js_api.py` is also clean (one-way dependency on `MainApp`).
   - Avoid over-splitting `SyncFrame` into artificial classes sharing mutable session state; trimming `bootstrap`, `config`, and raw disk/platform checks removes its real outer leaks.
4. **Keep `ui/preferences.py` in `ui/`:**
   - Preferences (`theme`, `locale`, `sync_folder`, `download_recordings`) are UI-owned settings replacing `localStorage` (ADR-0009). Moving them behind an `application/` port would leak UI concerns into the hexagon.

---

## 8. Folder Structure for Multiple Driving Adapters (GUI, CLI, Colab)

### Existing Non-GUI Driving Adapters & Packaging Constraints

- `idat-sync` already has two non-GUI driving adapters outside `ui/`:
  - `colab.ipynb`: `ipywidgets` notebook driving `AuthService` + `IDATSync` plus Google Drive post-processing (`weasyprint` HTML->PDF, `moviepy` video->MP3, `xattr user.drive.id` share links). *(Note: `colab.ipynb` is excluded from Ruff/Pylint/Mypy and currently has a stale `idat_sync.course_repository.invalidate_cache()` call from before ADR-0010.)*
  - `scripts/login_cli.py`: standalone terminal login script driving `create_auth_service(config)`.
- `src/idat_sync/ui/` is referenced in 6 build/packaging files:
  - `pyproject.toml` (`[tool.setuptools.package-data] "idat_sync.ui"`)
  - `buildozer.spec` (`icon.filename`)
  - `frontend/vite.config.ts` (`outDir`)
  - `.github/workflows/build_and_deploy.yml` (PyInstaller `--icon`, macOS `sips`, `--add-data`)
  - `src/idat_sync/ui/app.py` (`importlib.resources.files("idat_sync.ui")`)
  - `tests/test_architecture.py` + ADRs + `agent-os/standards/`

### Layout Comparison

| Layout | Description | Verdict |
| :--- | :--- | :--- |
| **Option A (Recommended)** | Keep `src/idat_sync/ui/` as-is; add peer driving package(s) alongside it (e.g., `src/idat_sync/cli/` or `src/idat_sync/colab.py`), with `colab.ipynb` at repo root. | **Best fit:** Zero build/CI/Buildozer churn, flat PEP 20 imports, AST rules enforce driving packages never import `infrastructure/`, `bootstrap`, or each other. |
| **Option B** | Cosmic Python `entrypoints/{gui,cli}/` | High packaging/CI churn (touches all 6 build files) for purely cosmetic renaming. |
| **Option C** | Strict textbook `adapters/{driving,driven}/` | Highest churn (moves both `ui/` and `infrastructure/` + every test/ADR/standard) and deeper Java-style nesting. |
