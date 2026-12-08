import {
  Show,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  type Component,
} from "solid-js";
import { appState, isReady } from "./bridge";
import { ActivityPanel } from "./components/ActivityPanel";
import { AuthOnboarding } from "./components/AuthOnboarding";
import { CourseMain, type FileFilter } from "./components/CourseMain";
import { Sidebar } from "./components/Sidebar";
import { SyncBar } from "./components/SyncBar";
import { useLocaleSync } from "./i18n";
import { useThemeSync } from "./theme";

export const App: Component = () => {
  useLocaleSync();
  useThemeSync();
  const [activeCourseId, setActiveCourseId] = createSignal<number | null>(null);
  const [filter, setFilter] = createSignal<FileFilter>("all");
  const [closedFolders, setClosedFolders] = createSignal<Record<string, boolean>>({});
  const [desktopSidebarOpen, setDesktopSidebarOpen] = createSignal(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = createSignal(false);
  const [activityOpen, setActivityOpen] = createSignal(false);
  const [flashFileId, setFlashFileId] = createSignal<string | null>(null);

  const [isDesktop, setIsDesktop] = createSignal(false);
  let desktopMql: MediaQueryList | undefined;
  const onDesktopChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
  createEffect(
    () => undefined,
    () => {
      desktopMql = window.matchMedia("(min-width: 60rem)");
      setIsDesktop(desktopMql.matches);
      desktopMql.addEventListener("change", onDesktopChange);
    },
  );
  onCleanup(() => desktopMql?.removeEventListener("change", onDesktopChange));

  createEffect(
    () => appState.is_syncing,
    (syncing, wasSyncing) => {
      if (!wasSyncing && syncing && isDesktop()) {
        setActivityOpen(true);
      }
    },
  );

  createEffect(
    () => {
      const courses = appState.courses;
      if (courses.length === 0) return null;
      const cur = activeCourseId();
      return cur !== null && courses.some((c) => c.id === cur)
        ? cur
        : courses[0].id;
    },
    (nextId) => {
      setActiveCourseId(nextId);
    },
  );

  const activeCourse = createMemo(
    () =>
      appState.courses.find((c) => c.id === activeCourseId()) ??
      appState.courses[0] ??
      null,
  );

  const toggleFolder = (id: string) => {
    setClosedFolders((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const toggleSidebar = () => {
    if (isDesktop()) {
      setDesktopSidebarOpen((v) => !v);
    } else {
      setMobileSidebarOpen((v) => {
        const next = !v;
        if (next) setActivityOpen(false);
        return next;
      });
    }
  };

  const toggleActivity = () => {
    setActivityOpen((v) => {
      const next = !v;
      if (next && !isDesktop()) setMobileSidebarOpen(false);
      return next;
    });
  };

  const jumpToFile = (courseId: number, fileId: string) => {
    setActiveCourseId(courseId);
    setFilter("all");
    setClosedFolders({});
    if (!isDesktop()) setActivityOpen(false);
    setFlashFileId(fileId);
    queueMicrotask(() => {
      const el = document.querySelector(`[data-file-id="${CSS.escape(fileId)}"]`);
      if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
    });
    window.setTimeout(() => {
      if (flashFileId() === fileId) setFlashFileId(null);
    }, 1600);
  };

  const showWorkspace = () =>
    appState.view === "sync" && Boolean(appState.folder_path);

  return (
    <div
      data-bridge-ready={isReady() ? "true" : "false"}
      class="h-full flex flex-col bg-surface overflow-hidden pt-[env(safe-area-inset-top,0px)] pb-[env(safe-area-inset-bottom,0px)]"
    >
      <Show when={showWorkspace()} fallback={<AuthOnboarding />}>
        <div class="flex-1 min-h-0 flex flex-col desk:grid desk:grid-cols-[auto_minmax(0,1fr)_auto] desk:grid-rows-[auto_minmax(0,1fr)_auto]">
          <Sidebar
            activeCourseId={activeCourseId}
            isDesktop={isDesktop}
            desktopOpen={desktopSidebarOpen}
            mobileOpen={mobileSidebarOpen}
            activityOpen={activityOpen}
            onToggleSidebar={toggleSidebar}
            onCloseMobile={() => setMobileSidebarOpen(false)}
            onToggleActivity={toggleActivity}
            onSelectCourse={(id) => {
              setActiveCourseId(id);
              setFilter("all");
              setMobileSidebarOpen(false);
            }}
          />
          <SyncBar onToggleActivity={toggleActivity} />
          <CourseMain
            course={activeCourse}
            filter={filter}
            onFilterChange={setFilter}
            closedFolders={closedFolders}
            onToggleFolder={toggleFolder}
            flashFileId={flashFileId}
          />
          <ActivityPanel
            open={activityOpen}
            onClose={() => setActivityOpen(false)}
            onJumpToFile={jumpToFile}
          />
        </div>
      </Show>
    </div>
  );
};
