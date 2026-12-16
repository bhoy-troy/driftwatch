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
              @focus="showSuggestions = filteredSuggestions.length > 0"
            />
            <ul
              v-if="showSuggestions && filteredSuggestions.length"
              class="absolute top-[calc(100%+4px)] right-0 left-0 z-20 m-0 max-h-[280px] list-none overflow-y-auto rounded-md border border-cr-border-light bg-white py-1 shadow-lg"
              role="listbox"
            >
              <li
                v-for="(s, i) in filteredSuggestions"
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
            :disabled="loading"
            title="Reload report data"
            @click="reloadData"
          >
            {{ loading ? "…" : "Refresh" }}
          </button>
        </div>

        <div
          v-if="error"
          class="mt-3 rounded-md border border-cr-danger-border bg-cr-danger-bg px-4 py-2 text-sm text-cr-danger-text"
        >
          {{ error }}
        </div>
      </div>
    </div>

    <main ref="mainScroll" class="min-h-0 flex-1 overflow-y-auto bg-white">
      <div class="mx-auto w-full max-w-[1400px] px-5">
        <div v-if="loading && allPackages.length === 0" class="py-6 text-cr-muted">
          Loading report…
        </div>

        <VersionTable
          v-if="!(loading && allPackages.length === 0)"
          :packages="packages"
          :distros="distros"
          :visible="visibleDistros"
          :highlight="highlightName"
          :empty-message="emptyMessage"
        />

        <div class="min-h-12 px-0 pt-4 pb-8 text-center text-xs text-cr-muted">
          <span v-if="!loading && packages.length"
            >{{ packages.length }} packages</span
          >
        </div>
      </div>
    </main>

    <Footer />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import DistroToggles from "./components/DistroToggles.vue";
import Footer from "./components/Footer.vue";
import VersionTable from "./components/VersionTable.vue";
import { clearCache, fetchReport } from "./composables/useApi.js";

const SEARCH_MIN_CHARS = 2;
const SUGGEST_LIMIT = 12;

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
const loading = ref(true);
const searchWrap = ref(null);
const mainScroll = ref(null);
const highlightName = ref(null);

const showSuggestions = ref(false);
const suggestIndex = ref(-1);

let searchTimer = null;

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
  return "No packages in report cache";
});

const filteredSuggestions = computed(() => {
  const q = searchInput.value.trim().toLowerCase();
  if (q.length < SEARCH_MIN_CHARS) return [];
  const exact = [];
  const prefix = [];
  const contains = [];
  for (const p of allPackages.value) {
    const name = p.name.toLowerCase();
    if (name === q) exact.push(p);
    else if (name.startsWith(q)) prefix.push(p);
    else if (name.includes(q)) contains.push(p);
  }
  return [...exact, ...prefix, ...contains].slice(0, SUGGEST_LIMIT);
});

function formatTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleDateString();
  } catch {
    return iso;
  }
}

async function loadData() {
  loading.value = true;
  error.value = null;
  try {
    const data = await fetchReport();
    allPackages.value = (data.packages || []).sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
    );
    generatedAt.value = data.generated_at || null;
    if (data.columns) {
      distros.value = data.columns.map((c) => ({
        key: c.key,
        label: c.label,
        default_visible: true,
      }));
      if (!visibleDistros.size) {
        distros.value.forEach((d) => visibleDistros.add(d.key));
      }
    }
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}

async function reloadData() {
  clearCache();
  await loadData();
}

function scrollToPackage(name) {
  highlightName.value = name;
  requestAnimationFrame(() => {
    const el = mainScroll.value?.querySelector(
      `tr[data-package="${CSS.escape(name)}"]`,
    );
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  });
}

function selectSuggestion(s) {
  searchInput.value = s.name;
  showSuggestions.value = false;
  suggestIndex.value = -1;
  scrollToPackage(s.name);
}

function onSearchInput() {
  clearTimeout(searchTimer);
  const q = searchInput.value.trim();
  showSuggestions.value = q.length >= SEARCH_MIN_CHARS;
  suggestIndex.value = filteredSuggestions.value.length ? 0 : -1;
  searchTimer = setTimeout(() => {
    if (q.length >= SEARCH_MIN_CHARS) {
      const match = filteredSuggestions.value[0];
      if (match) scrollToPackage(match.name);
    } else {
      highlightName.value = null;
    }
  }, 300);
}

function onSearchKeydown(e) {
  if (!showSuggestions.value || !filteredSuggestions.value.length) {
    if (e.key === "Enter") {
      clearTimeout(searchTimer);
      const match = filteredSuggestions.value[0];
      if (match) scrollToPackage(match.name);
    }
    return;
  }
  if (e.key === "ArrowDown") {
    e.preventDefault();
    suggestIndex.value = Math.min(
      suggestIndex.value + 1,
      filteredSuggestions.value.length - 1,
    );
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    suggestIndex.value = Math.max(suggestIndex.value - 1, 0);
  } else if (e.key === "Enter") {
    e.preventDefault();
    const s = filteredSuggestions.value[suggestIndex.value];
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

watch([() => route.name, statusFilter], () => {
  highlightName.value = null;
  if (mainScroll.value) mainScroll.value.scrollTop = 0;
});

onMounted(async () => {
  document.addEventListener("click", onDocClick);
  await loadData();
});

onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  document.removeEventListener("click", onDocClick);
});
</script>
