<template>
  <div class="flex h-dvh flex-col overflow-hidden bg-white">
    <div class="z-40 shrink-0 border-b border-cr-navbar bg-white">
      <div class="mx-auto w-full max-w-[1400px] px-5">
        <header
          class="mx-[-1.25rem] flex items-center gap-4 bg-cr-navbar px-5 py-2"
        >
          <div class="flex min-w-0 flex-wrap items-center gap-5">
            <h1 class="m-0 text-xl font-normal whitespace-nowrap text-white">
              <router-link
                to="/"
                class="text-inherit no-underline hover:opacity-90"
                >Driftwatch</router-link
              >
            </h1>
            <nav class="flex gap-4 text-sm" aria-label="Report views">
              <router-link
                to="/"
                class="nav-link text-white/65 no-underline hover:text-white"
                >Report</router-link
              >
              <router-link
                to="/unmapped"
                class="nav-link text-white/65 no-underline hover:text-white"
                >No Rawhide mapping</router-link
              >
            </nav>
          </div>
        </header>

        <p
          v-if="isUnmappedView"
          class="mt-4 rounded-md bg-cr-muted-bg px-4 py-3 text-[0.95rem] text-cr-text"
        >
          Packages with no Rawhide mapping in
          <a
            class="text-cr-link"
            href="https://release-monitoring.org/"
            target="_blank"
            rel="noopener noreferrer"
            >Release-Monitoring</a
          >
          ({{ summary?.no_fedora_mapping ?? 0 }}).
        </p>

        <div
          class="mt-4 flex flex-wrap items-center gap-4 rounded-md border border-cr-border-light bg-cr-muted-bg p-3"
        >
          <div class="min-w-0 flex-1">
            <DistroToggles
              v-if="distros.length"
              :distros="distros"
              :visible="visibleDistros"
              @toggle="toggleDistro"
            />
          </div>
          <div
            ref="searchWrap"
            class="relative ml-auto w-full max-w-[280px] flex-[0_1_280px]"
          >
            <input
              v-model="searchInput"
              type="search"
              placeholder="Search packages…"
              class="w-full rounded-md border border-cr-border-light bg-white px-3 py-1.5 text-base text-cr-text outline-none transition focus:border-[#86b7fe] focus:shadow-[0_0_0_0.25rem_rgba(13,110,253,0.25)]"
              autocomplete="off"
              @input="onSearchInput"
              @keydown="onSearchKeydown"
              @focus="showSuggestions = suggestions.length > 0"
            />
            <ul
              v-if="showSuggestions && suggestions.length"
              class="absolute top-[calc(100%+4px)] right-0 left-0 z-20 m-0 max-h-[280px] list-none overflow-y-auto rounded-md border border-cr-border-light bg-white py-1 shadow-lg"
              role="listbox"
            >
              <li
                v-for="(s, i) in suggestions"
                :key="s.name"
                :class="[
                  'flex cursor-pointer justify-between gap-3 px-3 py-2 text-sm',
                  i === suggestIndex
                    ? 'bg-cr-muted-bg'
                    : 'hover:bg-cr-muted-bg',
                ]"
                role="option"
                @mousedown.prevent="selectSuggestion(s)"
              >
                <span class="font-semibold text-cr-text">{{ s.name }}</span>
                <span v-if="s.upstream" class="text-xs text-cr-muted">{{
                  s.upstream
                }}</span>
              </li>
            </ul>
          </div>
        </div>

        <fieldset
          class="mt-3 flex flex-wrap items-center gap-x-4 gap-y-3 border-0 p-0"
          aria-label="Freshness filter"
        >
          <legend
            class="float-left mr-2 p-0 text-xs font-semibold tracking-wide text-cr-muted uppercase"
          >
            Show
          </legend>
          <label
            v-for="opt in statusOptions"
            :key="opt.value"
            class="inline-flex cursor-pointer items-center gap-1.5 text-sm text-cr-text"
          >
            <input
              v-model="statusFilter"
              type="radio"
              name="status-filter"
              class="accent-cr-primary"
              :value="opt.value"
            />
            {{ opt.label }}
          </label>
        </fieldset>

        <div
          v-if="summary"
          class="border-b border-cr-border-light py-2.5 text-sm text-cr-muted"
        >
          {{ summary.current }} current · {{ summary.behind }} behind ·
          {{ summary.unmapped }} unmapped · {{ summary.total }} total ·
          <router-link
            to="/unmapped"
            class="text-cr-link no-underline hover:underline"
            >{{ summary.no_fedora_mapping ?? 0 }} without Rawhide
            mapping</router-link
          >
          <span v-if="generatedAt" class="font-normal text-cr-muted">
            · cache {{ formatTime(generatedAt) }}
          </span>
          <span class="font-normal text-cr-muted">
            · showing {{ packages.length }}</span
          >
          <button
            type="button"
            class="ml-2 cursor-pointer rounded border border-cr-border-light bg-white px-2 py-0.5 text-xs text-cr-muted hover:border-cr-primary hover:text-cr-text disabled:cursor-wait disabled:opacity-50"
            :disabled="loading || loadingMore"
            title="Reload report from server"
            @click="resetAndLoad"
          >
            {{ loading || loadingMore ? "…" : "Refresh" }}
          </button>
        </div>

        <div
          v-if="error"
          class="mt-3 rounded-md border border-cr-danger-border bg-cr-danger-bg px-4 py-2 text-sm text-cr-danger-text"
        >
          {{ error }}
        </div>
        <div v-if="warning" class="pt-1 text-sm text-cr-behind">
          {{ warning }}
        </div>
      </div>
    </div>

    <main ref="mainScroll" class="min-h-0 flex-1 overflow-y-auto bg-white">
      <div class="mx-auto w-full max-w-[1400px] px-5">
        <div v-if="loading && packages.length === 0" class="py-6 text-cr-muted">
          Loading report…
        </div>

        <VersionTable
          v-if="!(loading && packages.length === 0)"
          :packages="packages"
          :distros="distros"
          :visible="visibleDistros"
          :refreshing="refreshingPackages"
          :highlight="highlightName"
          :empty-message="emptyMessage"
          @refresh="refreshRow"
        />

        <div class="min-h-12 px-0 pt-4 pb-8 text-center text-xs text-cr-muted">
          <span v-if="loadingMore">Loading packages…</span>
          <span v-else-if="!loading && packages.length"
            >{{ packages.length }} packages</span
          >
        </div>
      </div>
    </main>

    <Footer />
  </div>
</template>

<script setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch,
} from "vue";
import { useRoute } from "vue-router";
import DistroToggles from "./components/DistroToggles.vue";
import Footer from "./components/Footer.vue";
import VersionTable from "./components/VersionTable.vue";
import {
  getConfig,
  getReport,
  getSuggestions,
  refreshPackage,
} from "./composables/useApi.js";

const PAGE_SIZE = 30;
const SEARCH_DELAY_MS = 550;
const SUGGEST_DELAY_MS = 250;
const SEARCH_MIN_CHARS = 2;

const route = useRoute();
const isUnmappedView = computed(() => route.name === "unmapped");

const statusOptions = [
  { value: "all", label: "All" },
  { value: "current", label: "Current" },
  { value: "behind", label: "Behind" },
];
const statusFilter = ref("all");

const distros = ref([]);
const visibleDistros = reactive(new Set());
const allPackages = ref([]);
const generatedAt = ref(null);
const searchInput = ref("");
const error = ref(null);
const warning = ref(null);
const loading = ref(true);
const loadingMore = ref(false);
const scrollOffset = ref(0);
const searchWrap = ref(null);
const mainScroll = ref(null);
const refreshingPackages = reactive(new Set());
const highlightName = ref(null);

const suggestions = ref([]);
const showSuggestions = ref(false);
const suggestIndex = ref(-1);

const packages = computed(() => {
  let list = allPackages.value;
  if (isUnmappedView.value) {
    list = list.filter((p) => p.mapped === false);
  }
  if (statusFilter.value && statusFilter.value !== "all") {
    list = list.filter((p) => p.status === statusFilter.value);
  }
  return list;
});

const summary = computed(() => {
  const all = allPackages.value;
  if (!all.length) return null;
  return {
    total: all.length,
    current: all.filter((p) => p.status === "current").length,
    behind: all.filter((p) => p.status === "behind").length,
    unmapped: all.filter((p) => p.status === "unmapped").length,
    no_fedora_mapping: all.filter((p) => p.mapped === false).length,
  };
});

const emptyMessage = computed(() => {
  if (allPackages.value.length > 0) {
    if (isUnmappedView.value)
      return "No packages without a Rawhide Anitya mapping";
    if (statusFilter.value === "current")
      return "No current (up to date) packages";
    if (statusFilter.value === "behind") return "No behind packages";
  }
  return "No packages in report cache — run scripts/refresh_report.py";
});

let searchTimer = null;
let suggestTimer = null;
let populateToken = 0;

function mergePackages(incoming) {
  const byName = new Map(allPackages.value.map((p) => [p.name, p]));
  for (const p of incoming) {
    byName.set(p.name, p);
  }
  allPackages.value = [...byName.values()].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
  );
}

function formatTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleDateString();
  } catch {
    return iso;
  }
}

function reportQuery(extra = {}) {
  return {
    offset: scrollOffset.value,
    limit: PAGE_SIZE,
    ...extra,
  };
}

/** Fetch every page via offset/limit until the API reports no more. */
async function populateAll() {
  const token = ++populateToken;
  loadingMore.value = true;
  error.value = null;
  try {
    let hasMore = true;
    while (hasMore) {
      if (token !== populateToken) return;
      const page = await getReport(reportQuery());
      if (token !== populateToken) return;
      if (page.generated_at) generatedAt.value = page.generated_at;
      const batch = page.packages || [];
      mergePackages(batch);
      scrollOffset.value += batch.length;
      hasMore = Boolean(page.has_more) && batch.length > 0;
      loading.value = false;
    }
  } catch (e) {
    if (token === populateToken) error.value = e.message;
  } finally {
    if (token === populateToken) {
      loadingMore.value = false;
      loading.value = false;
    }
  }
}

async function resetAndLoad() {
  populateToken += 1;
  allPackages.value = [];
  scrollOffset.value = 0;
  loading.value = true;
  highlightName.value = null;
  searchInput.value = "";
  suggestions.value = [];
  showSuggestions.value = false;
  if (mainScroll.value) mainScroll.value.scrollTop = 0;
  await populateAll();
}

function pickSearchTarget(hits, needle) {
  const lower = needle.toLowerCase();
  return (
    hits.find((p) => p.name.toLowerCase() === lower) ||
    hits.find((p) => p.name.toLowerCase().startsWith(lower)) ||
    hits[0] ||
    null
  );
}

async function scrollToPackage(name) {
  highlightName.value = name;
  await nextTick();
  const root = mainScroll.value;
  for (let i = 0; i < 12; i++) {
    const el = root?.querySelector(`tr[data-package="${CSS.escape(name)}"]`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      return true;
    }
    await new Promise((r) => setTimeout(r, 40));
  }
  return false;
}

async function ensurePackageLoaded(name) {
  const existing = packages.value.find(
    (p) => p.name.toLowerCase() === name.toLowerCase(),
  );
  if (existing) return existing;

  // Pull from cache search (and live-fetch if missing)
  const page = await getReport({
    ...reportQuery({ offset: 0, limit: 100, q: name }),
  });
  if (page.generated_at) generatedAt.value = page.generated_at;
  const hits = page.packages || [];
  mergePackages(hits);

  let row = hits.find((p) => p.name.toLowerCase() === name.toLowerCase());
  if (row) return row;

  // Last resort: force live refresh for this exact name
  try {
    row = await refreshPackage(name);
    mergePackages([row]);
    return row;
  } catch {
    return hits[0] || null;
  }
}

async function runSearch(q) {
  const needle = q.trim();
  if (!needle) {
    warning.value = null;
    highlightName.value = null;
    return;
  }
  if (needle.length < SEARCH_MIN_CHARS) {
    warning.value = null;
    return;
  }
  error.value = null;
  warning.value = null;
  try {
    const page = await getReport({
      ...reportQuery({ offset: 0, limit: 100, q: needle }),
    });
    const hits = page.packages || [];
    mergePackages(hits);
    const target = pickSearchTarget(hits, needle);
    if (target) await scrollToPackage(target.name);
    else highlightName.value = null;
  } catch (e) {
    error.value = e.message;
    highlightName.value = null;
  }
}

async function fetchSuggestions(q) {
  const needle = q.trim();
  if (needle.length < SEARCH_MIN_CHARS) {
    suggestions.value = [];
    showSuggestions.value = false;
    suggestIndex.value = -1;
    return;
  }
  try {
    const data = await getSuggestions(needle);
    suggestions.value = data.suggestions || [];
    showSuggestions.value = suggestions.value.length > 0;
    suggestIndex.value = suggestions.value.length ? 0 : -1;
  } catch {
    suggestions.value = [];
    showSuggestions.value = false;
  }
}

async function selectSuggestion(s) {
  searchInput.value = s.name;
  showSuggestions.value = false;
  suggestions.value = [];
  suggestIndex.value = -1;
  clearTimeout(searchTimer);
  error.value = null;
  warning.value = null;
  try {
    const row = await ensurePackageLoaded(s.name);
    if (row) await scrollToPackage(row.name);
  } catch (e) {
    error.value = e.message;
  }
}

function onSearchInput() {
  clearTimeout(searchTimer);
  clearTimeout(suggestTimer);
  warning.value = null;
  const q = searchInput.value;
  suggestTimer = setTimeout(() => fetchSuggestions(q), SUGGEST_DELAY_MS);
  searchTimer = setTimeout(() => runSearch(q), SEARCH_DELAY_MS);
}

function onSearchKeydown(e) {
  if (!showSuggestions.value || !suggestions.value.length) {
    if (e.key === "Enter") {
      clearTimeout(searchTimer);
      runSearch(searchInput.value);
    }
    return;
  }
  if (e.key === "ArrowDown") {
    e.preventDefault();
    suggestIndex.value = Math.min(
      suggestIndex.value + 1,
      suggestions.value.length - 1,
    );
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    suggestIndex.value = Math.max(suggestIndex.value - 1, 0);
  } else if (e.key === "Enter") {
    e.preventDefault();
    const s = suggestions.value[suggestIndex.value];
    if (s) selectSuggestion(s);
  } else if (e.key === "Escape") {
    showSuggestions.value = false;
  }
}

function onDocClick(e) {
  if (searchWrap.value && !searchWrap.value.contains(e.target)) {
    showSuggestions.value = false;
  }
}

function toggleDistro(key) {
  if (visibleDistros.has(key)) visibleDistros.delete(key);
  else visibleDistros.add(key);
}

async function refreshRow(name) {
  if (refreshingPackages.has(name)) return;
  refreshingPackages.add(name);
  error.value = null;
  warning.value = null;
  try {
    const row = await refreshPackage(name);
    mergePackages([row]);
  } catch (e) {
    warning.value = e.message;
  } finally {
    refreshingPackages.delete(name);
  }
}

watch([() => route.name, statusFilter], () => {
  highlightName.value = null;
  if (mainScroll.value) mainScroll.value.scrollTop = 0;
});

onMounted(async () => {
  document.addEventListener("click", onDocClick);
  try {
    const config = await getConfig();
    distros.value = config.distros;
    config.distros.forEach((d) => {
      if (d.default_visible !== false) visibleDistros.add(d.key);
    });
  } catch (e) {
    error.value = e.message;
    loading.value = false;
    return;
  }
  await resetAndLoad();
});

onBeforeUnmount(() => {
  populateToken += 1;
  clearTimeout(searchTimer);
  clearTimeout(suggestTimer);
  document.removeEventListener("click", onDocClick);
});
</script>
