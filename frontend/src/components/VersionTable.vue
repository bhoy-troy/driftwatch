<template>
  <table
    class="version-table w-full border-separate border-spacing-0 overflow-hidden rounded border border-[#666] font-mono text-sm"
  >
    <thead>
      <tr>
        <th
          class="border-b border-cr-border px-3 py-2.5 text-center font-bold text-cr-text"
        ></th>
        <th
          class="border-b border-cr-border px-3 py-2.5 text-left font-bold text-cr-text"
        >
          Package
        </th>
        <th
          class="border-b border-cr-border px-3 py-2.5 text-left font-bold text-cr-text"
        >
          Upstream
        </th>
        <th
          v-for="distro in visibleDistros"
          :key="distro.key"
          class="border-b border-cr-border px-3 py-2.5 text-center font-bold text-cr-text"
        >
          {{ distro.label }}
        </th>
      </tr>
    </thead>
    <tbody>
      <tr v-if="packages.length === 0">
        <td
          class="px-3 py-6 text-left font-sans text-cr-muted"
          :colspan="3 + visibleDistros.length"
        >
          {{ emptyMessage }}
        </td>
      </tr>
      <tr
        v-for="pkg in packages"
        :key="pkg.name"
        :data-package="pkg.name"
        :class="
          highlight === pkg.name
            ? '[&>td]:bg-cr-highlight [&>td]:shadow-[inset_3px_0_0_var(--color-cr-primary)]'
            : ''
        "
      >
        <td class="w-10 border-b border-cr-border bg-white p-1 text-center">
          <button
            type="button"
            class="h-7 w-7 cursor-pointer rounded border border-cr-border-light bg-white text-sm leading-none text-cr-muted hover:border-cr-primary hover:text-cr-text disabled:cursor-wait disabled:opacity-50"
            :disabled="refreshing.has(pkg.name)"
            :title="`Refresh ${pkg.name}`"
            @click="emit('refresh', pkg.name)"
          >
            {{ refreshing.has(pkg.name) ? "…" : "↻" }}
          </button>
        </td>
        <td
          class="border-b border-cr-border bg-white px-3 py-2 text-left font-semibold"
        >
          <a
            v-if="anityaUrl(pkg)"
            class="text-cr-link no-underline hover:underline"
            :href="anityaUrl(pkg)"
            target="_blank"
            rel="noopener noreferrer"
            :title="`Open ${pkg.name} on release-monitoring.org`"
          >
            {{ pkg.name }}
          </a>
          <span v-else>{{ pkg.name }}</span>
        </td>
        <td class="border-b border-cr-border bg-white px-3 py-2 text-left">
          <a
            class="text-cr-link no-underline hover:underline"
            :href="fedoraSrcUrl(pkg.name)"
            target="_blank"
            rel="noopener noreferrer"
            :title="`Open ${pkg.name} on src.fedoraproject.org`"
          >
            <span v-if="pkg.upstream">{{ pkg.upstream }}</span>
            <span v-else class="text-cr-muted">—</span>
          </a>
        </td>
        <td
          v-for="distro in visibleDistros"
          :key="distro.key"
          :class="[
            'border-b border-cr-border bg-white px-3 py-2 text-center',
            versionClass(pkg.versions?.[distro.key], pkg.upstream),
          ]"
        >
          {{ pkg.versions?.[distro.key] ?? "—" }}
        </td>
      </tr>
    </tbody>
  </table>

  <div class="mt-4 flex gap-5 font-sans text-sm text-cr-muted">
    <span
      ><span
        class="mr-1 inline-block h-2 w-2 rounded-full bg-cr-current"
      ></span>
      Current</span
    >
    <span
      ><span class="mr-1 inline-block h-2 w-2 rounded-full bg-cr-behind"></span>
      Behind</span
    >
    <span
      ><span class="mr-1 inline-block h-2 w-2 rounded-full bg-cr-muted"></span>
      Missing</span
    >
  </div>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
  packages: { type: Array, required: true },
  distros: { type: Array, required: true },
  visible: { type: Set, required: true },
  refreshing: { type: Set, default: () => new Set() },
  highlight: { type: String, default: null },
  emptyMessage: { type: String, default: "No packages in report" },
});

const emit = defineEmits(["refresh"]);

const visibleDistros = computed(() =>
  props.distros.filter((d) => props.visible.has(d.key)),
);

function versionClass(version, upstream) {
  if (version == null || version === "") return "font-semibold text-cr-muted";
  if (upstream && version === upstream) return "font-semibold text-cr-current";
  return "font-semibold text-cr-behind";
}

function anityaUrl(pkg) {
  if (pkg.anitya_project_id != null) {
    return `https://release-monitoring.org/project/${pkg.anitya_project_id}`;
  }
  return null;
}

function fedoraSrcUrl(name) {
  return `https://src.fedoraproject.org/rpms/${encodeURIComponent(name)}`;
}
</script>
