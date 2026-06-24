const state = {
  scan: null,
  selectedClusterId: null,
  update: null,
  pollTimer: null,
};

const $ = (id) => document.getElementById(id);

function lines(value) {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function fmtDate(seconds) {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleDateString();
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || response.statusText);
  }
  return data;
}

async function init() {
  document.querySelectorAll("[data-path]").forEach((button) => {
    button.addEventListener("click", () => addRoot(button.dataset.path));
  });
  $("thresholdInput").addEventListener("input", () => {
    $("thresholdValue").textContent = Number($("thresholdInput").value).toFixed(2);
  });
  $("scanButton").addEventListener("click", startScan);
  $("sortSelect").addEventListener("change", renderClusters);
  $("filterInput").addEventListener("input", renderClusters);
  $("exportSelectedButton").addEventListener("click", () => exportClusters([state.selectedClusterId].filter(Boolean)));
  $("exportAllButton").addEventListener("click", () => exportClusters([]));
  $("checkUpdateButton").addEventListener("click", checkUpdate);
  $("applyUpdateButton").addEventListener("click", applyUpdate);

  try {
    const status = await api("/api/status");
    $("versionLabel").textContent = `v${status.version} / ${status.modelsReady ? "models ready" : "models pending"}`;
    const current = await api("/api/scan/current");
    if (current.scan) {
      state.scan = current.scan;
      renderScan();
    } else {
      renderClusters();
    }
  } catch (error) {
    $("progressText").textContent = error.message;
  }
}

function addRoot(path) {
  const existing = new Set(lines($("rootsInput").value));
  existing.add(path);
  $("rootsInput").value = Array.from(existing).join("\n");
}

async function startScan() {
  $("scanButton").disabled = true;
  $("progressText").textContent = "Starting scan";
  state.selectedClusterId = null;
  try {
    const payload = {
      roots: lines($("rootsInput").value),
      threshold: Number($("thresholdInput").value),
      maxImages: Number($("maxImagesInput").value || 0),
      minDetection: Number($("minDetectionInput").value || 0.7),
      recursive: $("recursiveInput").checked,
    };
    const response = await api("/api/scan/start", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error(response.error || "Scan did not start");
    }
    pollScan();
  } catch (error) {
    $("scanButton").disabled = false;
    $("progressText").textContent = error.message;
  }
}

async function pollScan() {
  clearTimeout(state.pollTimer);
  try {
    const response = await api("/api/scan/status");
    const job = response.job;
    if (!job) {
      $("scanButton").disabled = false;
      return;
    }
    const progress = job.progress || {};
    if (progress.phase === "scan") {
      $("progressText").textContent = `${progress.processed || 0} / ${progress.total || 0}`;
    } else {
      $("progressText").textContent = progress.message || progress.phase || "Working";
    }
    if (job.done) {
      $("scanButton").disabled = false;
      if (job.error) {
        $("progressText").textContent = job.error;
        return;
      }
      state.scan = job.result;
      $("progressText").textContent = "Scan complete";
      renderScan();
      return;
    }
    state.pollTimer = setTimeout(pollScan, 900);
  } catch (error) {
    $("scanButton").disabled = false;
    $("progressText").textContent = error.message;
  }
}

function renderScan() {
  const scan = state.scan;
  $("imageCount").textContent = scan?.imageCount || 0;
  $("faceCount").textContent = scan?.faceCount || 0;
  $("clusterCount").textContent = scan?.clusterCount || 0;
  $("elapsedCount").textContent = `${scan?.elapsedSeconds || 0}s`;
  renderClusters();
}

function sortedClusters() {
  const scan = state.scan;
  if (!scan) return [];
  const filter = $("filterInput").value.trim().toLowerCase();
  const sort = $("sortSelect").value;
  let clusters = [...scan.clusters];
  if (filter) {
    clusters = clusters.filter((cluster) => {
      const haystack = [
        cluster.id,
        cluster.label,
        ...cluster.faces.slice(0, 30).map((face) => `${face.name} ${face.path}`),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(filter);
    });
  }
  clusters.sort((a, b) => {
    if (sort === "quality") return b.averageQuality - a.averageQuality;
    if (sort === "similarity") return b.averageSimilarity - a.averageSimilarity;
    return b.faceCount - a.faceCount;
  });
  return clusters;
}

function renderClusters() {
  const grid = $("clusterGrid");
  const clusters = sortedClusters();
  if (!clusters.length) {
    grid.innerHTML = `<div class="empty">No clusters to show.</div>`;
    renderDetail(null);
    return;
  }
  grid.innerHTML = clusters
    .map((cluster) => {
      const selected = cluster.id === state.selectedClusterId ? " selected" : "";
      return `
        <article class="cluster-card${selected}" data-cluster="${cluster.id}">
          <img src="${cluster.representativeThumb}" alt="">
          <div class="body">
            <h3>${cluster.label}</h3>
            <div class="metric-row">
              <span>${cluster.faceCount} faces</span>
              <span>${cluster.imageCount} files</span>
              <span>q ${cluster.averageQuality}</span>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
  grid.querySelectorAll("[data-cluster]").forEach((card) => {
    card.addEventListener("click", () => {
      state.selectedClusterId = card.dataset.cluster;
      renderClusters();
      renderDetail(clusters.find((cluster) => cluster.id === state.selectedClusterId));
    });
  });
  const selected = clusters.find((cluster) => cluster.id === state.selectedClusterId) || clusters[0];
  if (!state.selectedClusterId && selected) {
    state.selectedClusterId = selected.id;
    renderClusters();
    return;
  }
  renderDetail(selected);
}

function renderDetail(cluster) {
  if (!cluster) {
    $("detailTitle").textContent = "No cluster selected";
    $("detailMeta").textContent = "Run a scan to review correlated faces.";
    $("faceList").innerHTML = "";
    return;
  }
  $("detailTitle").textContent = cluster.label;
  $("detailMeta").textContent = `${cluster.faceCount} faces across ${cluster.imageCount} images / similarity ${cluster.averageSimilarity}`;
  $("faceList").innerHTML = cluster.faces
    .slice(0, 80)
    .map(
      (face) => `
      <div class="face-item">
        <img src="${face.thumb}" alt="">
        <div>
          <strong>${face.name}</strong>
          <small>q ${face.quality} / sim ${face.similarity} / ${fmtDate(face.mtime)}</small>
          <small>${face.path}</small>
        </div>
      </div>
    `,
    )
    .join("");
}

async function exportClusters(clusterIds) {
  if (!state.scan) {
    $("exportText").textContent = "Run a scan first.";
    return;
  }
  try {
    $("exportText").textContent = "Exporting";
    const result = await api("/api/export", {
      method: "POST",
      body: JSON.stringify({
        clusterIds,
        destination: $("exportPathInput").value.trim(),
        limitPerCluster: 30,
      }),
    });
    $("exportText").textContent = `${result.count} files copied`;
  } catch (error) {
    $("exportText").textContent = error.message;
  }
}

async function checkUpdate() {
  $("updateText").textContent = "Checking GitHub";
  $("applyUpdateButton").disabled = true;
  try {
    state.update = await api("/api/update/check");
    if (!state.update.ok) {
      $("updateText").textContent = state.update.error || "Update check failed";
      return;
    }
    if (state.update.newer && state.update.downloadUrl) {
      $("updateText").textContent = `v${state.update.latest} is available`;
      $("applyUpdateButton").disabled = false;
    } else {
      $("updateText").textContent = `Current v${state.update.current}`;
    }
  } catch (error) {
    $("updateText").textContent = error.message;
  }
}

async function applyUpdate() {
  if (!state.update?.downloadUrl) return;
  $("applyUpdateButton").disabled = true;
  $("updateText").textContent = "Downloading update";
  try {
    await api("/api/update/apply", {
      method: "POST",
      body: JSON.stringify({ downloadUrl: state.update.downloadUrl }),
    });
    $("updateText").textContent = "Updater launched";
  } catch (error) {
    $("updateText").textContent = error.message;
  }
}

init();
