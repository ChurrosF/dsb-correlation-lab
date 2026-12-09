(function () {
  "use strict";

  const API_BASE = "api/v1alpha1";
  const DEFAULT_QUERY =
    'k8s:Deployment.v1.apps:{"namespace":"test-social-network","name":"user-service"}';
  const DEFAULT_GOALS = ["trace:span", "log:infrastructure"];
  const SINCE_MS = {
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "6h": 6 * 60 * 60 * 1000,
    "24h": 24 * 60 * 60 * 1000,
  };
  const LAYOUTS = ["breadthfirst", "cose", "concentric"];

  const DOMAIN_META = {
    k8s: { color: "#2563eb", shape: "round-rectangle", label: "Kubernetes" },
    log: { color: "#d97706", shape: "ellipse", label: "Logs" },
    metric: { color: "#059669", shape: "hexagon", label: "Métricas" },
    trace: { color: "#7c3aed", shape: "diamond", label: "Traces" },
    alert: { color: "#dc2626", shape: "octagon", label: "Alertas" },
    incident: { color: "#be123c", shape: "octagon", label: "Incidentes" },
    netflow: { color: "#0891b2", shape: "rectangle", label: "Netflow" },
    mock: { color: "#64748b", shape: "ellipse", label: "Mock" },
    other: { color: "#64748b", shape: "ellipse", label: "Outros" },
  };

  const PRESETS = [
    {
      label: "Deployment user-service",
      query:
        'k8s:Deployment.v1.apps:{"namespace":"test-social-network","name":"user-service"}',
    },
    {
      label: "Pod user-service",
      query:
        'k8s:Pod.v1:{"namespace":"test-social-network","labels":{"service":"user-service"}}',
    },
    {
      label: "Deployment nginx-thrift",
      query:
        'k8s:Deployment.v1.apps:{"namespace":"test-social-network","name":"nginx-thrift"}',
    },
    {
      label: "Logs user-service",
      query:
        'log:infrastructure:{"namespace":"test-social-network","labels":{"service":"user-service"}}',
    },
    {
      label: "Métricas user-service",
      query: 'metric:metric:{namespace="test-social-network",deployment="user-service"}',
    },
    {
      label: "Traces do namespace test-social-network",
      query: 'trace:span:{resource.k8s.namespace.name="test-social-network"}',
    },
    {
      label: "Fluxos de rede (netflow)",
      query: 'netflow:network:{SrcK8S_Namespace="test-social-network"}',
    },
  ];

  const GOAL_PRESETS = [
    "trace:span",
    "log:infrastructure",
    "metric:metric",
    "netflow:network",
    "k8s:Pod.v1",
    "k8s:Event.v1",
  ];

  const dom = {
    apiStatus: document.getElementById("apiStatus"),
    apiStatusText: document.getElementById("apiStatusText"),
    grafanaLink: document.getElementById("grafanaLink"),
    startQuery: document.getElementById("startQuery"),
    presetChips: document.getElementById("presetChips"),
    modeTabs: Array.from(document.querySelectorAll(".mode-tab")),
    neighboursControls: document.getElementById("neighboursControls"),
    goalsControls: document.getElementById("goalsControls"),
    depth: document.getElementById("depth"),
    depthValue: document.getElementById("depthValue"),
    goalsInput: document.getElementById("goalsInput"),
    goalChips: document.getElementById("goalChips"),
    since: document.getElementById("since"),
    limit: document.getElementById("limit"),
    runBtn: document.getElementById("runBtn"),
    filterText: document.getElementById("filterText"),
    domainFilters: document.getElementById("domainFilters"),
    clearFiltersBtn: document.getElementById("clearFiltersBtn"),
    summary: document.getElementById("summary"),
    elapsed: document.getElementById("elapsed"),
    graphWarnings: document.getElementById("graphWarnings"),
    cy: document.getElementById("cy"),
    loadingOverlay: document.getElementById("loadingOverlay"),
    emptyState: document.getElementById("emptyState"),
    fitBtn: document.getElementById("fitBtn"),
    layoutBtn: document.getElementById("layoutBtn"),
    pngBtn: document.getElementById("pngBtn"),
    rulesToggle: document.getElementById("rulesToggle"),
    graphHint: document.getElementById("graphHint"),
    detailsPanel: document.getElementById("detailsPanel"),
    detailsPlaceholder: document.getElementById("detailsPlaceholder"),
    detailsContent: document.getElementById("detailsContent"),
    toast: document.getElementById("toast"),
  };

  const state = {
    cy: null,
    graph: null,
    startClass: null,
    appliedQuery: DEFAULT_QUERY,
    mode: "neighbours",
    depth: 2,
    goals: DEFAULT_GOALS.slice(),
    since: "1h",
    limit: 100,
    constraint: null,
    hiddenDomains: new Set(),
    filterText: "",
    showRules: false,
    layoutIndex: 0,
    autoSelect: null,
    selected: null,
    objectCache: new Map(),
    objectErrors: new Map(),
    objectDisplayLimit: new Map(),
    runSeq: 0,
    toastTimer: null,
  };

  const numberFormatter = new Intl.NumberFormat("pt-BR");

  const GRAFANA_BASE = (function () {
    const params = new URLSearchParams(window.location.search);
    const override = params.get("grafana");
    if (override) return override.replace(/\/+$/, "");
    const host = window.location.hostname || "localhost";
    return window.location.protocol + "//" + host + ":3000";
  })();

  function apiUrl(path) {
    return API_BASE + path;
  }

  async function api(path, options) {
    const opts = options || {};
    const headers = Object.assign(
      { Accept: "application/json" },
      opts.headers || {}
    );
    const response = await fetch(apiUrl(path), Object.assign({}, opts, { headers }));
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        data = text;
      }
    }
    if (!response.ok) {
      let message = "HTTP " + response.status;
      if (data && typeof data === "object") {
        message = data.error || data.message || JSON.stringify(data);
      } else if (typeof data === "string" && data.trim()) {
        message = data;
      }
      throw new Error(message);
    }
    return data;
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      }[char];
    });
  }

  function domainOf(className) {
    return String(className || "").split(":")[0] || "other";
  }

  function domainMeta(domain) {
    return DOMAIN_META[domain] || DOMAIN_META.other;
  }

  function domainLabel(domain) {
    return domainMeta(domain).label;
  }

  function friendlyName(className) {
    const pieces = String(className || "").split(":");
    const domain = pieces[0];
    const klass = pieces.slice(1).join(":");
    if (domain === "k8s") return klass.split(".")[0] || klass;
    if (domain === "log") {
      if (klass === "infrastructure") return "Logs (infra)";
      if (klass === "application") return "Logs (app)";
      if (klass === "audit") return "Logs (audit)";
      return "Logs (" + klass + ")";
    }
    const labels = {
      metric: "Métricas",
      trace: "Spans",
      alert: "Alertas",
      incident: "Incidentes",
      netflow: "Fluxos",
      mock: "Mock",
    };
    return labels[domain] || klass || domain;
  }

  function formatNumber(value) {
    return numberFormatter.format(Number(value) || 0);
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function parseGoals(value) {
    return String(value || "")
      .split(/[,\n]/)
      .map(function (item) {
        return item.trim();
      })
      .filter(Boolean);
  }

  function toDate(value) {
    if (value == null || value === "") return null;
    if (typeof value === "number" || /^\d+$/.test(String(value))) {
      const numeric = Number(value);
      if (numeric > 1e17) return new Date(numeric / 1e6);
      if (numeric > 1e14) return new Date(numeric / 1e3);
      if (numeric > 1e11) return new Date(numeric);
      if (numeric > 1e9) return new Date(numeric * 1000);
    }
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function formatDateTime(value) {
    const date = toDate(value);
    return date ? date.toLocaleString("pt-BR") : String(value || "");
  }

  function formatTime(value) {
    const date = toDate(value);
    return date
      ? date.toLocaleTimeString("pt-BR", { hour12: false })
      : String(value || "");
  }

  function formatDuration(value) {
    if (value == null || value === "") return "";
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return String(value);
    if (numeric >= 1e6) return (numeric / 1e6).toFixed(2) + " ms";
    if (numeric >= 1e3) return (numeric / 1e3).toFixed(2) + " µs";
    return numeric + " ns";
  }

  function escapePromValue(value) {
    return String(value).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  }

  function grafanaExploreLink(datasource, query) {
    const left = {
      datasource: datasource,
      queries: [Object.assign({ refId: "A" }, query)],
      range: { from: "now-1h", to: "now" },
    };
    return (
      GRAFANA_BASE +
      "/explore?orgId=1&left=" +
      encodeURIComponent(JSON.stringify(left))
    );
  }

  function grafanaPromLink(expr) {
    return grafanaExploreLink(
      { type: "prometheus", uid: "prometheus" },
      { expr: expr, instant: false, range: true }
    );
  }

  function grafanaLokiLink(expr) {
    return grafanaExploreLink(
      { type: "loki", uid: "loki" },
      { expr: expr, queryType: "range" }
    );
  }

  function grafanaTempoLink(expr) {
    return grafanaExploreLink(
      { type: "tempo", uid: "tempo" },
      { query: expr, queryType: "traceql" }
    );
  }

  function promqlFromLabels(labels) {
    const data = labels || {};
    const ignored = new Set([
      "__name__",
      "job",
      "instance",
      "uid",
      "container_id",
      "image_id",
    ]);
    const name = data.__name__ || "";
    const selectors = Object.keys(data)
      .filter(function (key) {
        return !ignored.has(key) && data[key] !== undefined && data[key] !== "";
      })
      .map(function (key) {
        return key + '="' + escapePromValue(data[key]) + '"';
      });
    return name + (selectors.length ? "{" + selectors.join(",") + "}" : "");
  }

  function renderLinks(links) {
    const valid = (links || []).filter(function (link) {
      return link && link.href;
    });
    if (!valid.length) return "";
    return (
      '<div class="links-row">' +
      valid
        .map(function (link) {
          return (
            '<a class="link-pill" href="' +
            escapeHtml(link.href) +
            '" target="_blank" rel="noreferrer">' +
            escapeHtml(link.label) +
            "</a>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function rawJson(value) {
    let text;
    try {
      text = JSON.stringify(value, null, 2);
    } catch (error) {
      text = String(value);
    }
    if (text.length > 30000) {
      text = text.slice(0, 30000) + "\n... (JSON truncado)";
    }
    return (
      '<details class="raw-json"><summary>JSON bruto</summary><pre>' +
      escapeHtml(text) +
      "</pre></details>"
    );
  }

  function renderLogLines(objects) {
    return (
      '<div class="log-lines">' +
      objects
        .map(function (object) {
          const timestamp =
            object.observed_timestamp ||
            object.timestamp ||
            object.time ||
            object.ts ||
            "";
          const body =
            object.body != null
              ? object.body
              : object.line != null
              ? object.line
              : object.message != null
              ? object.message
              : JSON.stringify(object);
          const level = object.detected_level || object.level || "";
          const levelClass = /error|fatal|panic/i.test(level)
            ? "pill pill-error"
            : /warn/i.test(level)
            ? "pill pill-warn"
            : "pill";
          return (
            '<div class="log-line"><span class="log-time">' +
            escapeHtml(formatTime(timestamp)) +
            '</span><span class="log-body">' +
            (level
              ? '<span class="' + levelClass + '">' + escapeHtml(level) + "</span> "
              : "") +
            escapeHtml(body) +
            "</span></div>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function flattenAttributes(attributes) {
    if (!attributes) return [];
    if (Array.isArray(attributes)) {
      return attributes.map(function (attribute) {
        return [
          attribute.key || attribute.name || "",
          attributeValue(attribute.value != null ? attribute.value : attribute.v),
        ];
      });
    }
    if (typeof attributes === "object") {
      return Object.keys(attributes).map(function (key) {
        return [key, attributeValue(attributes[key])];
      });
    }
    return [];
  }

  function attributeValue(value) {
    if (value == null) return "";
    if (typeof value !== "object") return String(value);
    if (value.stringValue != null) return String(value.stringValue);
    if (value.intValue != null) return String(value.intValue);
    if (value.doubleValue != null) return String(value.doubleValue);
    if (value.boolValue != null) return String(value.boolValue);
    try {
      return JSON.stringify(value);
    } catch (error) {
      return String(value);
    }
  }

  function kvGrid(entries) {
    const valid = (entries || []).filter(function (entry) {
      return entry && entry[1] !== undefined && entry[1] !== "";
    });
    if (!valid.length) return "";
    return (
      '<dl class="kv-grid">' +
      valid
        .map(function (entry) {
          return (
            "<dt>" +
            escapeHtml(entry[0]) +
            "</dt><dd>" +
            escapeHtml(entry[1]) +
            "</dd>"
          );
        })
        .join("") +
      "</dl>"
    );
  }

  function tagsFromObject(values, maxItems) {
    const keys = Object.keys(values || {});
    if (!keys.length) return "";
    const limit = maxItems || 10;
    const tags = keys.slice(0, limit).map(function (key) {
      return (
        '<span class="tag" title="' +
        escapeHtml(key + "=" + values[key]) +
        '"><strong>' +
        escapeHtml(key) +
        "</strong>" +
        escapeHtml(values[key]) +
        "</span>"
      );
    });
    if (keys.length > limit) {
      tags.push('<span class="tag">+' + (keys.length - limit) + "</span>");
    }
    return '<div class="object-meta">' + tags.join("") + "</div>";
  }

  function k8sStatusSummary(object) {
    const kind = object.kind;
    if (kind === "Pod") {
      const status = object.status || {};
      const containers = status.containerStatuses || [];
      const ready = containers.filter(function (container) {
        return container.ready;
      }).length;
      const restarts = containers.reduce(function (total, container) {
        return total + (container.restartCount || 0);
      }, 0);
      return [
        status.phase,
        containers.length ? ready + "/" + containers.length + " prontos" : "",
        restarts ? restarts + " reinícios" : "",
      ]
        .filter(Boolean)
        .join(" · ");
    }
    if (["Deployment", "ReplicaSet", "StatefulSet"].indexOf(kind) >= 0) {
      const status = object.status || {};
      const total =
        status.replicas != null
          ? status.replicas
          : object.spec && object.spec.replicas != null
          ? object.spec.replicas
          : 0;
      return (status.readyReplicas || 0) + "/" + total + " réplicas prontas";
    }
    if (kind === "Event") {
      return [object.type, object.reason, object.message]
        .filter(Boolean)
        .join(" · ");
    }
    if (object.status && object.status.phase) return object.status.phase;
    return "";
  }

  function k8sLinks(object) {
    const metadata = object.metadata || {};
    const name = metadata.name;
    const namespace = metadata.namespace;
    const labels = metadata.labels || {};
    if (!name || !namespace) return [];
    const links = [];
    if (object.kind === "Pod") {
      const logSelector =
        '{kubernetes_namespace_name="' +
        escapePromValue(namespace) +
        '",kubernetes_pod_name="' +
        escapePromValue(name) +
        '"}';
      links.push({ label: "Logs no Grafana", href: grafanaLokiLink(logSelector) });
      links.push({
        label: "Métricas no Grafana",
        href: grafanaPromLink(
          'sum(rate(container_cpu_usage_seconds_total{namespace="' +
            escapePromValue(namespace) +
            '",pod="' +
            escapePromValue(name) +
            '",container!=""}[5m]))'
        ),
      });
      links.push({
        label: "Traces no Grafana",
        href: grafanaTempoLink(
          '{resource.k8s.pod.name="' + escapePromValue(name) + '"}'
        ),
      });
    } else if (object.kind === "Deployment") {
      const app = labels.app || name;
      links.push({
        label: "Logs no Grafana",
        href: grafanaLokiLink(
          '{kubernetes_namespace_name="' +
            escapePromValue(namespace) +
            '",kubernetes_labels_app="' +
            escapePromValue(app) +
            '"}'
        ),
      });
      links.push({
        label: "Réplicas no Grafana",
        href: grafanaPromLink(
          'kube_deployment_status_replicas{namespace="' +
            escapePromValue(namespace) +
            '",deployment="' +
            escapePromValue(name) +
            '"}'
        ),
      });
      links.push({
        label: "Traces no Grafana",
        href: grafanaTempoLink(
          '{resource.k8s.deployment.name="' + escapePromValue(name) + '"}'
        ),
      });
    }
    return links;
  }

  function renderK8sCard(object) {
    const metadata = object.metadata || {};
    const kind = object.kind || "Objeto";
    const name = metadata.name || "";
    const namespace = metadata.namespace || "";
    const status = k8sStatusSummary(object);
    const containers = (object.spec && object.spec.containers) || [];
    const owners = metadata.ownerReferences || [];
    const entries = [];
    if (status) entries.push(["Status", status]);
    if (namespace) entries.push(["Namespace", namespace]);
    if (metadata.creationTimestamp) {
      entries.push(["Criado em", formatDateTime(metadata.creationTimestamp)]);
    }
    if (object.spec && object.spec.nodeName) {
      entries.push(["Node", object.spec.nodeName]);
    }
    if (object.status && object.status.podIP) {
      entries.push(["Pod IP", object.status.podIP]);
    }
    if (object.spec && object.spec.serviceAccountName) {
      entries.push(["ServiceAccount", object.spec.serviceAccountName]);
    }
    if (owners.length) {
      entries.push([
        "Owner",
        owners
          .map(function (owner) {
            return owner.kind + "/" + owner.name;
          })
          .join(", "),
      ]);
    }
    const containerTags = containers.length
      ? '<div class="object-meta">' +
        containers
          .map(function (container) {
            return (
              '<span class="tag" title="' +
              escapeHtml(container.image || "") +
              '"><strong>container</strong>' +
              escapeHtml(container.name || "") +
              "</span>"
            );
          })
          .join("") +
        "</div>"
      : "";
    return (
      '<article class="object-card"><div class="object-head"><div class="object-title"><strong>' +
      escapeHtml(kind + (name ? " / " + name : "")) +
      "</strong><span>" +
      escapeHtml(namespace ? namespace : "cluster") +
      "</span></div></div>" +
      '<div class="object-body">' +
      kvGrid(entries) +
      containerTags +
      tagsFromObject(metadata.labels, 8) +
      renderLinks(k8sLinks(object)) +
      "</div>" +
      rawJson(object) +
      "</article>"
    );
  }

  function renderMetricCard(object) {
    const labels = object.labels || {};
    const name = labels.__name__ || "série";
    const href = grafanaPromLink(promqlFromLabels(labels) + "[5m]");
    return (
      '<article class="object-card"><div class="object-head"><div class="object-title"><strong>' +
      escapeHtml(name) +
      "</strong><span>" +
      escapeHtml(promqlFromLabels(labels)) +
      "</span></div></div>" +
      '<div class="object-body">' +
      tagsFromObject(labels, 10) +
      renderLinks([{ label: "Ver série no Grafana", href: href }]) +
      "</div>" +
      rawJson(object) +
      "</article>"
    );
  }

  function renderTraceCard(object) {
    const attributes = flattenAttributes(
      object.attributes || object.attributesMap
    );
    const resourceAttributes = flattenAttributes(
      object.resource && object.resource.attributes
    );
    const traceId = object.traceID || object.traceId || object.trace_id;
    const spanId = object.spanID || object.spanId || object.span_id;
    const serviceName =
      object.serviceName ||
      object.service_name ||
      (object.resource && object.resource.service && object.resource.service.name) ||
      "";
    const title = object.name || object.spanName || object.operationName || "Span";
    const entries = [];
    if (traceId) entries.push(["Trace ID", traceId]);
    if (spanId) entries.push(["Span ID", spanId]);
    if (serviceName) entries.push(["Serviço", serviceName]);
    if (object.startTimeUnixNano || object.startTime) {
      entries.push([
        "Início",
        formatDateTime(object.startTimeUnixNano || object.startTime),
      ]);
    }
    if (object.duration != null) {
      entries.push(["Duração", formatDuration(object.duration)]);
    }
    (attributes || []).slice(0, 12).forEach(function (entry) {
      entries.push(entry);
    });
    const links = [];
    if (traceId) {
      links.push({
        label: "Trace no Grafana",
        href: grafanaTempoLink('{trace:id="' + escapePromValue(traceId) + '"}'),
      });
    }
    return (
      '<article class="object-card"><div class="object-head"><div class="object-title"><strong>' +
      escapeHtml(title) +
      "</strong><span>" +
      escapeHtml(serviceName || "trace") +
      "</span></div></div>" +
      '<div class="object-body">' +
      kvGrid(entries) +
      (resourceAttributes.length
        ? '<div class="object-meta">' +
          resourceAttributes
            .slice(0, 8)
            .map(function (entry) {
              return (
                '<span class="tag"><strong>' +
                escapeHtml(entry[0]) +
                "</strong>" +
                escapeHtml(entry[1]) +
                "</span>"
              );
            })
            .join("") +
          "</div>"
        : "") +
      renderLinks(links) +
      "</div>" +
      rawJson(object) +
      "</article>"
    );
  }

  function renderNetflowCard(object) {
    const source = [
      object.SrcK8S_Type,
      object.SrcK8S_Namespace,
      object.SrcK8S_Name,
    ]
      .filter(Boolean)
      .join(" / ");
    const destination = [
      object.DstK8S_Type,
      object.DstK8S_Namespace,
      object.DstK8S_Name,
    ]
      .filter(Boolean)
      .join(" / ");
    const title = source && destination ? source + " → " + destination : "Fluxo";
    const entries = [];
    if (object.Proto) entries.push(["Protocolo", object.Proto]);
    if (object.SrcPort != null) {
      entries.push([
        "Portas",
        String(object.SrcPort) + " → " + String(object.DstPort || ""),
      ]);
    }
    if (object.Bytes != null) entries.push(["Bytes", formatNumber(object.Bytes)]);
    if (object.Packets != null) {
      entries.push(["Pacotes", formatNumber(object.Packets)]);
    }
    if (object.SrcK8S_OwnerName) {
      entries.push([
        "Origem",
        object.SrcK8S_OwnerType + " / " + object.SrcK8S_OwnerName,
      ]);
    }
    if (object.DstK8S_OwnerName) {
      entries.push([
        "Destino",
        object.DstK8S_OwnerType + " / " + object.DstK8S_OwnerName,
      ]);
    }
    const link = grafanaLokiLink('{job="netflow"} | json | DstK8S_Name="' +
      escapePromValue(object.DstK8S_Name || "") + '"');
    return (
      '<article class="object-card"><div class="object-head"><div class="object-title"><strong>' +
      escapeHtml(title) +
      "</strong><span>netflow</span></div></div>" +
      '<div class="object-body">' +
      kvGrid(entries) +
      renderLinks([{ label: "Fluxos no Grafana", href: link }]) +
      "</div>" +
      rawJson(object) +
      "</article>"
    );
  }

  function renderGenericCard(object) {
    return (
      '<article class="object-card"><div class="object-head"><div class="object-title"><strong>' +
      escapeHtml(object.kind || object.name || "Objeto") +
      "</strong><span>JSON</span></div></div>" +
      '<div class="object-body">' +
      rawJson(object) +
      "</div></article>"
    );
  }

  function renderObjectCard(object, domain) {
    if (domain === "k8s") return renderK8sCard(object);
    if (domain === "metric") return renderMetricCard(object);
    if (domain === "trace") return renderTraceCard(object);
    if (domain === "netflow") return renderNetflowCard(object);
    return renderGenericCard(object);
  }

  function renderObjectsArea(node) {
    const area = document.getElementById("nodeObjects");
    if (!area) return;
    const queries = (node.data("queries") || []).filter(function (query) {
      return (query.count || 0) > 0;
    });
    if (!queries.length) {
      area.innerHTML =
        '<div class="empty-details">Esta classe não retornou consultas com objetos.</div>';
      return;
    }
    area.innerHTML = queries
      .map(function (query, index) {
        const objects = state.objectCache.get(query.query);
        const error = state.objectErrors.get(query.query);
        const domain = domainOf(query.query);
        const title =
          queries.length > 1 ? "Consulta " + (index + 1) : "Objetos retornados";
        if (error) {
          return (
            '<div class="object-group"><div class="object-toolbar"><span class="section-title">' +
            title +
            '</span></div><div class="error-box">' +
            escapeHtml(error) +
            "</div></div>"
          );
        }
        if (!objects) {
          return (
            '<div class="object-group"><div class="object-toolbar"><span class="section-title">' +
            title +
            '</span></div><div class="empty-details">Objetos ainda não carregados.</div></div>'
          );
        }
        if (!objects.length) {
          return (
            '<div class="object-group"><div class="object-toolbar"><span class="section-title">' +
            title +
            '</span></div><div class="empty-details">A consulta não retornou objetos.</div></div>'
          );
        }
        const limit = state.objectDisplayLimit.get(query.query) || 20;
        const visible = objects.slice(0, limit);
        const content =
          domain === "log"
            ? renderLogLines(visible)
            : '<div class="object-list">' +
              visible
                .map(function (object) {
                  return renderObjectCard(object, domain);
                })
                .join("") +
              "</div>";
        const more =
          objects.length > limit
            ? '<button class="more-button" type="button" data-action="more-objects" data-query="' +
              escapeHtml(query.query) +
              '">Mostrar mais (' +
              (objects.length - limit) +
              " restantes)</button>"
            : "";
        return (
          '<div class="object-group"><div class="object-toolbar"><span class="section-title">' +
          title +
          '</span><span class="muted">' +
          formatNumber(objects.length) +
          " objeto(s)</span></div>" +
          content +
          more +
          "</div>"
        );
      })
      .join("");
  }

  async function fetchObjects(query) {
    const params = new URLSearchParams({ query: query });
    if (state.constraint) {
      params.set("constraint.start", state.constraint.start);
      params.set("constraint.end", state.constraint.end);
      params.set("constraint.limit", String(state.constraint.limit));
    }
    const data = await api("/objects?" + params.toString());
    return Array.isArray(data) ? data : [];
  }

  async function loadObjectsForNode(node, auto) {
    if (!node) return;
    const queries = (node.data("queries") || []).filter(function (query) {
      return (query.count || 0) > 0;
    });
    if (!queries.length) {
      renderObjectsArea(node);
      return;
    }
    const nodeId = node.id();
    const pending = queries.filter(function (query) {
      return (
        !state.objectCache.has(query.query) &&
        !state.objectErrors.has(query.query)
      );
    });
    if (pending.length) {
      const button = document.getElementById("loadObjectsBtn");
      if (button) {
        button.disabled = true;
        button.textContent = "Carregando objetos...";
      }
      const area = document.getElementById("nodeObjects");
      if (area && !auto) {
        area.innerHTML = '<div class="empty-details">Consultando objetos...</div>';
      }
      await Promise.all(
        pending.map(async function (query) {
          try {
            const objects = await fetchObjects(query.query);
            state.objectCache.set(query.query, objects);
          } catch (error) {
            state.objectErrors.set(query.query, error.message || String(error));
          }
        })
      );
    }
    if (!state.selected || state.selected.type !== "node") return;
    if (state.selected.node.id() !== nodeId) return;
    renderObjectsArea(node);
    const button = document.getElementById("loadObjectsBtn");
    if (button) {
      button.disabled = false;
      button.textContent = "Atualizar objetos";
    }
    if (!auto) {
      const errors = queries
        .map(function (query) {
          return state.objectErrors.get(query.query);
        })
        .filter(Boolean);
      if (errors.length) showToast("Falha ao carregar objetos: " + errors[0]);
    }
  }

  function renderQueryStatuses(query) {
    return (query.statuses || [])
      .map(function (status) {
        const label =
          (status.status || "status") +
          (status.count != null ? " × " + formatNumber(status.count) : "");
        const cls = /error|fail|crash/i.test(status.status || "")
          ? "pill pill-error"
          : /warn|pending/i.test(status.status || "")
          ? "pill pill-warn"
          : "pill pill-ok";
        return '<span class="' + cls + '">' + escapeHtml(label) + "</span>";
      })
      .join("");
  }

  function renderNodeDetails(node) {
    const data = node.data();
    const meta = domainMeta(data.domain);
    const queries = data.queries || [];
    const loadable = queries.filter(function (query) {
      return (query.count || 0) > 0;
    });
    const cached = loadable.length
      ? loadable.every(function (query) {
          return (
            state.objectCache.has(query.query) ||
            state.objectErrors.has(query.query)
          );
        })
      : true;
    const queryCards = queries.length
      ? queries
          .map(function (query) {
            return (
              '<div class="query-card"><code>' +
              escapeHtml(query.query) +
              '</code><div class="query-meta"><span class="pill">' +
              formatNumber(query.count || 0) +
              " resultado(s)</span>" +
              renderQueryStatuses(query) +
              "</div></div>"
            );
          })
          .join("")
      : '<div class="empty-details">O grafo não incluiu consultas para esta classe.</div>';
    const statusPills = queries
      .flatMap(function (query) {
        return query.statuses || [];
      })
      .map(function (status) {
        const label =
          (status.status || "status") +
          (status.count != null ? " × " + formatNumber(status.count) : "");
        return '<span class="pill pill-ok">' + escapeHtml(label) + "</span>";
      })
      .join("");
    dom.detailsContent.innerHTML =
      '<div class="details-head" style="--domain-color:' +
      meta.color +
      '"><button class="close-details" type="button" data-action="close-details" aria-label="Fechar detalhes">×</button>' +
      '<span class="domain-badge">' +
      escapeHtml(domainLabel(data.domain)) +
      "</span><h2>" +
      escapeHtml(data.friendly) +
      '</h2><code class="class-code">' +
      escapeHtml(node.id()) +
      "</code></div>" +
      '<div class="detail-stat-grid"><div class="detail-stat"><strong>' +
      formatNumber(data.count || 0) +
      "</strong><span>objetos</span></div>" +
      '<div class="detail-stat"><strong>' +
      formatNumber(queries.length) +
      "</strong><span>consultas</span></div></div>" +
      (statusPills
        ? '<div class="object-meta">' + statusPills + "</div>"
        : "") +
      '<h3 class="section-title">Consultas do Korrel8r</h3>' +
      '<div class="query-list">' +
      queryCards +
      "</div>" +
      (loadable.length
        ? '<button id="loadObjectsBtn" class="load-button" type="button">' +
          (cached ? "Atualizar objetos" : "Carregar objetos") +
          "</button>" +
          '<div id="nodeObjects"></div>'
        : '<div class="empty-details">Esta classe não retornou objetos para inspecionar.</div>');

    const button = document.getElementById("loadObjectsBtn");
    if (button) {
      button.addEventListener("click", function () {
        loadable.forEach(function (query) {
          state.objectCache.delete(query.query);
          state.objectErrors.delete(query.query);
          state.objectDisplayLimit.delete(query.query);
        });
        loadObjectsForNode(node, false);
      });
    }
    if (loadable.length) {
      if (cached) {
        renderObjectsArea(node);
      } else if ((data.count || 0) <= 100) {
        loadObjectsForNode(node, true);
      } else {
        renderObjectsArea(node);
      }
    }
  }

  function selectNode(node) {
    if (!state.cy) return;
    state.selected = { type: "node", node: node };
    const neighbourhood = node.closedNeighborhood();
    state.cy.elements().removeClass("dimmed");
    state.cy.elements().not(neighbourhood).addClass("dimmed");
    state.cy.$(":selected").unselect();
    node.select();
    dom.detailsPlaceholder.classList.add("hidden");
    dom.detailsContent.classList.remove("hidden");
    dom.detailsPanel.classList.remove("is-empty");
    renderNodeDetails(node);
    writeUrlState();
  }

  function renderEdgeDetails(edge) {
    const data = edge.data();
    const rules = data.rules || [];
    const sourceDomain = domainOf(data.source);
    const meta = domainMeta(sourceDomain);
    const rulesHtml = rules.length
      ? rules
          .map(function (rule) {
            const queries = rule.queries || [];
            return (
              '<div class="query-card"><strong>' +
              escapeHtml(rule.name || "regra") +
              "</strong>" +
              (queries.length
                ? '<div class="query-list" style="margin-top:7px">' +
                  queries
                    .map(function (query) {
                      return (
                        '<div class="query-card" style="background:#ffffff"><code>' +
                        escapeHtml(query.query) +
                        '</code><div class="query-meta"><span class="pill">' +
                        formatNumber(query.count || 0) +
                        " resultado(s)</span></div></div>"
                      );
                    })
                    .join("") +
                  "</div>"
                : '<p class="hint">A regra não gerou consultas com resultados.</p>') +
              "</div>"
            );
          })
          .join("")
      : '<div class="empty-details">As regras desta aresta não vieram na resposta. Ative "Mostrar regras" e execute a busca novamente.</div>';
    dom.detailsContent.innerHTML =
      '<div class="details-head" style="--domain-color:' +
      meta.color +
      '"><button class="close-details" type="button" data-action="close-details" aria-label="Fechar detalhes">×</button>' +
      '<span class="domain-badge">Relação</span><h2>' +
      escapeHtml(friendlyName(data.source)) +
      " → " +
      escapeHtml(friendlyName(data.target)) +
      '</h2><code class="class-code">' +
      escapeHtml(data.source + " → " + data.target) +
      "</code></div>" +
      '<div class="detail-stat-grid"><div class="detail-stat"><strong>' +
      formatNumber(rules.length) +
      "</strong><span>regras</span></div>" +
      '<div class="detail-stat"><strong>' +
      formatNumber(
        rules.reduce(function (total, rule) {
          return total + (rule.queries || []).length;
        }, 0)
      ) +
      "</strong><span>consultas</span></div></div>" +
      '<h3 class="section-title">Regras seguidas</h3>' +
      '<div class="query-list">' +
      rulesHtml +
      "</div>";
  }

  function selectEdge(edge) {
    if (!state.cy) return;
    state.selected = { type: "edge", edge: edge };
    state.cy.elements().removeClass("dimmed");
    state.cy.$(":selected").unselect();
    edge.select();
    dom.detailsPlaceholder.classList.add("hidden");
    dom.detailsContent.classList.remove("hidden");
    dom.detailsPanel.classList.remove("is-empty");
    renderEdgeDetails(edge);
    writeUrlState();
  }

  function clearSelection() {
    if (state.cy) {
      state.cy.$(":selected").unselect();
      state.cy.elements().removeClass("dimmed");
    }
    state.selected = null;
    dom.detailsContent.classList.add("hidden");
    dom.detailsContent.innerHTML = "";
    dom.detailsPlaceholder.classList.remove("hidden");
    dom.detailsPanel.classList.add("is-empty");
    writeUrlState();
  }

  function graphStyles() {
    return [
      {
        selector: "node",
        style: {
          "background-color": "data(color)",
          "border-color": "#ffffff",
          "border-width": 2,
          color: "#0f172a",
          "font-family":
            'ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif',
          "font-size": 11,
          "font-weight": 650,
          height: "data(size)",
          label: "data(label)",
          shape: "data(shape)",
          "shadow-blur": 14,
          "shadow-color": "#0f172a",
          "shadow-offset-x": 0,
          "shadow-offset-y": 2,
          "shadow-opacity": 0.16,
          "text-halign": "center",
          "text-margin-y": 5,
          "text-max-width": 130,
          "text-valign": "bottom",
          "text-wrap": "wrap",
          "transition-duration": "150ms",
          "transition-property": "opacity, border-width, border-color",
          width: "data(size)",
        },
      },
      {
        selector: "node:selected",
        style: {
          "border-color": "#0f172a",
          "border-width": 5,
        },
      },
      {
        selector: "node.dimmed",
        style: {
          opacity: 0.16,
        },
      },
      {
        selector: "edge",
        style: {
          "arrow-scale": 1.1,
          "curve-style": "bezier",
          "font-family":
            'ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif',
          "font-size": 8,
          "line-color": "#94a3b8",
          label: "data(displayLabel)",
          "overlay-opacity": 0,
          "target-arrow-color": "#94a3b8",
          "target-arrow-shape": "triangle",
          "text-background-color": "#f8fafc",
          "text-background-opacity": 0.92,
          "text-background-padding": "2px",
          "text-rotation": "autorotate",
          color: "#475569",
          width: 1.8,
        },
      },
      {
        selector: "edge:selected",
        style: {
          "line-color": "#4f46e5",
          "target-arrow-color": "#4f46e5",
          width: 3,
        },
      },
      {
        selector: "edge.dimmed",
        style: {
          opacity: 0.12,
        },
      },
      {
        selector: ".filtered",
        style: {
          display: "none",
        },
      },
      {
        selector: ".show-rules",
        style: {
          opacity: 1,
        },
      },
    ];
  }

  function ruleLabel(rules) {
    const names = (rules || [])
      .map(function (rule) {
        return rule.name;
      })
      .filter(Boolean);
    if (!names.length) return "";
    if (names.length <= 2) return names.join(", ");
    return names.slice(0, 2).join(", ") + " +" + (names.length - 2);
  }

  function buildElements(graph, startClass) {
    const nodes = (graph.nodes || []).filter(function (node) {
      return node && node.class;
    });
    const nodeIds = new Set(
      nodes.map(function (node) {
        return node.class;
      })
    );
    const nodeElements = nodes.map(function (node) {
      const domain = domainOf(node.class);
      const meta = domainMeta(domain);
      const count = Number(node.count || 0);
      const size = clamp(44 + 16 * Math.log10(count + 1), 44, 118);
      return {
        group: "nodes",
        data: {
          id: node.class,
          class: node.class,
          domain: domain,
          friendly: friendlyName(node.class),
          count: count,
          queries: node.queries || [],
          statuses: node.statuses || [],
          result: node.result || null,
          color: meta.color,
          shape: meta.shape,
          size: size,
          label:
            friendlyName(node.class) +
            "\n" +
            formatNumber(count) +
            (count === 1 ? " objeto" : " objetos"),
        },
      };
    });
    const edgeElements = (graph.edges || [])
      .filter(function (edge) {
        return edge && nodeIds.has(edge.start) && nodeIds.has(edge.goal);
      })
      .map(function (edge, index) {
        const label = ruleLabel(edge.rules);
        return {
          group: "edges",
          data: {
            id: "edge-" + index + "-" + edge.start + "-" + edge.goal,
            source: edge.start,
            target: edge.goal,
            rules: edge.rules || [],
            ruleLabel: label,
            displayLabel: state.showRules ? label : "",
          },
        };
      });
    const preferredRoot =
      startClass && nodeIds.has(startClass)
        ? startClass
        : nodeElements.length
        ? nodeElements[0].data.id
        : null;
    return {
      elements: nodeElements.concat(edgeElements),
      root: preferredRoot,
      nodeCount: nodeElements.length,
      edgeCount: edgeElements.length,
    };
  }

  function runLayout(name) {
    if (!state.cy) return;
    const layoutName = name || LAYOUTS[state.layoutIndex];
    const roots = state.startClass
      ? state.cy.$id(state.startClass)
      : state.cy.collection();
    const options = {
      name: layoutName,
      animate: true,
      animationDuration: 450,
      fit: true,
      padding: 52,
    };
    if (layoutName === "breadthfirst") {
      options.directed = true;
      options.spacingFactor = 1.8;
      options.avoidOverlap = true;
      options.nodeDimensionsIncludeLabels = true;
      if (roots.length) options.roots = roots;
    } else if (layoutName === "cose") {
      options.nodeRepulsion = 12000;
      options.idealEdgeLength = 120;
      options.gravity = 0.18;
      options.numIter = 800;
      options.nodeDimensionsIncludeLabels = true;
    } else {
      options.minNodeSpacing = 45;
      options.nodeDimensionsIncludeLabels = true;
    }
    state.cy.layout(options).run();
  }

  function applyFilters() {
    if (!state.cy) return;
    const text = state.filterText.trim().toLowerCase();
    state.cy.nodes().forEach(function (node) {
      const domainHidden = state.hiddenDomains.has(node.data("domain"));
      const classText = String(node.id()).toLowerCase();
      const friendly = String(node.data("friendly") || "").toLowerCase();
      const textMismatch =
        text && classText.indexOf(text) < 0 && friendly.indexOf(text) < 0;
      if (domainHidden || textMismatch) node.addClass("filtered");
      else node.removeClass("filtered");
    });
    state.cy.edges().forEach(function (edge) {
      if (
        edge.source().hasClass("filtered") ||
        edge.target().hasClass("filtered")
      ) {
        edge.addClass("filtered");
      } else {
        edge.removeClass("filtered");
      }
    });
  }

  function applyEdgeLabels() {
    if (!state.cy) return;
    state.cy.edges().forEach(function (edge) {
      edge.data(
        "displayLabel",
        state.showRules ? edge.data("ruleLabel") || "" : ""
      );
    });
  }

  function renderDomainFilters() {
    if (!state.graph) {
      dom.domainFilters.innerHTML =
        '<p class="hint">Execute uma busca para ver os domínios disponíveis.</p>';
      return;
    }
    const counts = new Map();
    (state.graph.nodes || []).forEach(function (node) {
      const domain = domainOf(node.class);
      counts.set(domain, (counts.get(domain) || 0) + 1);
    });
    const domains = Array.from(counts.keys()).sort(function (a, b) {
      return domainLabel(a).localeCompare(domainLabel(b), "pt-BR");
    });
    dom.domainFilters.innerHTML = domains
      .map(function (domain) {
        const meta = domainMeta(domain);
        const checked = state.hiddenDomains.has(domain) ? "" : " checked";
        return (
          '<label class="domain-filter"><input type="checkbox" data-domain="' +
          escapeHtml(domain) +
          '"' +
          checked +
          '><span class="domain-dot" style="--dot:' +
          meta.color +
          '"></span><span>' +
          escapeHtml(domainLabel(domain)) +
          '</span><span class="count">' +
          counts.get(domain) +
          "</span></label>"
        );
      })
      .join("");
  }

  function renderSummary(graph, nodeCount, edgeCount, elapsedMs) {
    const objectCount = (graph.nodes || []).reduce(function (total, node) {
      return total + (Number(node.count) || 0);
    }, 0);
    dom.summary.innerHTML =
      '<div class="summary-item"><strong>' +
      formatNumber(nodeCount) +
      "</strong><span>classes</span></div>" +
      '<div class="summary-item"><strong>' +
      formatNumber(edgeCount) +
      "</strong><span>arestas</span></div>" +
      '<div class="summary-item"><strong>' +
      formatNumber(objectCount) +
      "</strong><span>objetos</span></div>";
    dom.elapsed.textContent = elapsedMs != null ? elapsedMs + " ms" : "";
    const warnings = [];
    if (graph.truncation) {
      warnings.push(
        "Busca truncada: " +
          (graph.truncation.condition || "limite") +
          " = " +
          graph.truncation.limit
      );
    }
    if (graph.errors && graph.errors.length) {
      graph.errors.forEach(function (error) {
        warnings.push(
          typeof error === "string" ? error : JSON.stringify(error)
        );
      });
    }
    dom.graphWarnings.innerHTML = warnings.length
      ? warnings
          .map(function (warning) {
            return '<div class="warning-box">' + escapeHtml(warning) + "</div>";
          })
          .join("")
      : "";
  }

  function renderGraph(graph, startClass, elapsedMs) {
    state.graph = graph;
    state.startClass = startClass;
    if (state.cy) {
      state.cy.destroy();
      state.cy = null;
    }
    const built = buildElements(graph, startClass);
    if (!built.elements.length) {
      state.startClass = null;
      dom.emptyState.classList.remove("hidden");
      dom.graphHint.classList.add("hidden");
      dom.domainFilters.innerHTML =
        '<p class="hint">Nenhum domínio para filtrar.</p>';
      renderSummary(graph, 0, 0, elapsedMs);
      clearSelection();
      return;
    }
    state.startClass = built.root;
    dom.emptyState.classList.add("hidden");
    dom.graphHint.classList.remove("hidden");
    state.cy = cytoscape({
      container: dom.cy,
      elements: built.elements,
      style: graphStyles(),
      wheelSensitivity: 0.22,
      minZoom: 0.15,
      maxZoom: 2.5,
      boxSelectionEnabled: false,
      selectionType: "single",
    });
    state.cy.on("tap", "node", function (event) {
      selectNode(event.target);
    });
    state.cy.on("tap", "edge", function (event) {
      selectEdge(event.target);
    });
    state.cy.on("tap", function (event) {
      if (event.target === state.cy) clearSelection();
    });
    state.cy.on("mouseover", "node, edge", function () {
      if (state.cy) state.cy.container().style.cursor = "pointer";
    });
    state.cy.on("mouseout", "node, edge", function () {
      if (state.cy) state.cy.container().style.cursor = "default";
    });
    state.cy.on("dblclick", "node", function (event) {
      state.cy.animate({ fit: { eles: event.target.closedNeighborhood(), padding: 80 } }, { duration: 300 });
    });
    runLayout(LAYOUTS[state.layoutIndex]);
    applyFilters();
    applyEdgeLabels();
    renderDomainFilters();
    renderSummary(graph, built.nodeCount, built.edgeCount, elapsedMs);
    clearSelection();
    if (state.autoSelect) {
      const target = state.cy.$id(state.autoSelect);
      state.autoSelect = null;
      if (target.length) {
        if (target.isEdge()) selectEdge(target);
        else selectNode(target);
      }
    }
  }

  function setStatus(kind, text) {
    dom.apiStatus.className = "status status-" + kind;
    dom.apiStatusText.textContent = text;
  }

  function showToast(message, kind) {
    if (state.toastTimer) window.clearTimeout(state.toastTimer);
    dom.toast.textContent = message;
    dom.toast.className = "toast" + (kind === "ok" ? " toast-ok" : "");
    dom.toast.classList.remove("hidden");
    state.toastTimer = window.setTimeout(function () {
      dom.toast.classList.add("hidden");
    }, 6000);
  }

  async function checkApi() {
    setStatus("loading", "Conectando à API");
    try {
      const domains = await api("/domains");
      const active = (domains || []).filter(function (domain) {
        return domain.stores && domain.stores.length;
      });
      setStatus(
        "ok",
        "API conectada · " +
          active.length +
          " domínio(s) com store"
      );
      dom.apiStatus.title = (domains || [])
        .map(function (domain) {
          return (
            domain.name +
            ": " +
            (domain.stores && domain.stores.length
              ? "configurado"
              : "sem store")
          );
        })
        .join("\n");
    } catch (error) {
      setStatus("error", "API indisponível");
      dom.apiStatus.title = error.message || String(error);
      showToast("Não foi possível falar com o Korrel8r: " + error.message);
    }
  }

  function readUrlState() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("q")) dom.startQuery.value = params.get("q");
    if (params.get("depth")) {
      state.depth = clamp(Number(params.get("depth")) || 2, 1, 4);
      dom.depth.value = String(state.depth);
      dom.depthValue.textContent = String(state.depth);
    }
    if (params.get("goals")) {
      state.goals = parseGoals(params.get("goals"));
      dom.goalsInput.value = state.goals.join(", ");
    }
    if (params.get("since") && SINCE_MS[params.get("since")]) {
      state.since = params.get("since");
      dom.since.value = state.since;
    }
    if (params.get("limit")) {
      state.limit = clamp(Number(params.get("limit")) || 100, 10, 1000);
      dom.limit.value = String(state.limit);
    }
    if (params.get("layout")) {
      const layoutIndex = LAYOUTS.indexOf(params.get("layout"));
      if (layoutIndex >= 0) state.layoutIndex = layoutIndex;
    }
    if (params.get("select")) state.autoSelect = params.get("select");
    if (params.get("mode") === "goals") {
      setMode("goals");
    } else {
      setMode("neighbours");
    }
  }

  function writeUrlState() {
    const params = new URLSearchParams();
    params.set("q", state.appliedQuery || dom.startQuery.value.trim());
    params.set("mode", state.mode);
    if (state.mode === "neighbours") {
      params.set("depth", String(state.depth));
    } else {
      params.set("goals", state.goals.join(","));
    }
    params.set("since", state.since);
    params.set("limit", String(state.limit));
    params.set("layout", LAYOUTS[state.layoutIndex]);
    if (state.selected) {
      const selectedId =
        state.selected.type === "node"
          ? state.selected.node.id()
          : state.selected.edge.id();
      if (selectedId) params.set("select", selectedId);
    }
    window.history.replaceState(
      null,
      "",
      window.location.pathname + "?" + params.toString()
    );
  }

  function setMode(mode) {
    state.mode = mode;
    dom.modeTabs.forEach(function (tab) {
      const active = tab.dataset.mode === mode;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    dom.neighboursControls.classList.toggle("hidden", mode !== "neighbours");
    dom.goalsControls.classList.toggle("hidden", mode !== "goals");
  }

  function renderPresets() {
    dom.presetChips.innerHTML = PRESETS.map(function (preset) {
      return (
        '<button class="chip" type="button" data-query="' +
        escapeHtml(preset.query) +
        '">' +
        escapeHtml(preset.label) +
        "</button>"
      );
    }).join("");
    dom.presetChips.querySelectorAll("button").forEach(function (button) {
      button.addEventListener("click", function () {
        dom.startQuery.value = button.dataset.query;
        runSearch();
      });
    });
  }

  function renderGoalChips() {
    dom.goalChips.innerHTML = GOAL_PRESETS.map(function (goal) {
      const active = state.goals.indexOf(goal) >= 0;
      return (
        '<button class="chip' +
        (active ? " active" : "") +
        '" type="button" data-goal="' +
        escapeHtml(goal) +
        '">' +
        escapeHtml(goal) +
        "</button>"
      );
    }).join("");
    dom.goalChips.querySelectorAll("button").forEach(function (button) {
      button.addEventListener("click", function () {
        const goal = button.dataset.goal;
        const index = state.goals.indexOf(goal);
        if (index >= 0) state.goals.splice(index, 1);
        else state.goals.push(goal);
        dom.goalsInput.value = state.goals.join(", ");
        renderGoalChips();
      });
    });
  }

  async function runSearch() {
    const startQuery = dom.startQuery.value.trim();
    if (!startQuery || startQuery.split(":").length < 3) {
      showToast("Consulta inválida: use o formato DOMÍNIO:CLASSE:SELETOR.");
      dom.startQuery.focus();
      return;
    }
    state.appliedQuery = startQuery;
    state.depth = clamp(Number(dom.depth.value) || 2, 1, 4);
    state.since = dom.since.value;
    state.limit = clamp(Number(dom.limit.value) || 100, 10, 1000);
    state.goals = parseGoals(dom.goalsInput.value);
    if (state.mode === "goals" && !state.goals.length) {
      showToast("Informe ao menos uma classe-alvo para a busca por objetivos.");
      dom.goalsInput.focus();
      return;
    }
    const end = new Date();
    const start = new Date(end.getTime() - SINCE_MS[state.since]);
    state.constraint = {
      start: start.toISOString(),
      end: end.toISOString(),
      limit: state.limit,
    };
    const body = {
      start: {
        queries: [startQuery],
        constraint: state.constraint,
      },
    };
    let path;
    if (state.mode === "neighbours") {
      body.depth = state.depth;
      path = "/graphs/neighbors?rules=true&errors=true";
    } else {
      body.goals = state.goals;
      path = "/graphs/goals?rules=true&errors=true";
    }
    const queryParts = startQuery.split(":");
    const startClass = queryParts[0] + ":" + queryParts[1];
    const sequence = ++state.runSeq;
    const startedAt = performance.now();
    dom.runBtn.disabled = true;
    dom.runBtn.textContent = "Correlacionando...";
    dom.loadingOverlay.classList.remove("hidden");
    dom.emptyState.classList.add("hidden");
    state.objectCache.clear();
    state.objectErrors.clear();
    state.objectDisplayLimit.clear();
    try {
      const graph = await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (sequence !== state.runSeq) return;
      const elapsed = Math.round(performance.now() - startedAt);
      renderGraph(graph || { nodes: [], edges: [] }, startClass, elapsed);
      writeUrlState();
      if (!(graph && graph.nodes && graph.nodes.length)) {
        showToast(
          "A busca não retornou classes. Verifique a consulta e a janela de tempo.",
          "ok"
        );
      }
    } catch (error) {
      if (sequence !== state.runSeq) return;
      state.graph = null;
      state.startClass = null;
      if (state.cy) {
        state.cy.destroy();
        state.cy = null;
      }
      dom.emptyState.classList.remove("hidden");
      dom.graphHint.classList.add("hidden");
      dom.domainFilters.innerHTML =
        '<p class="hint">Nenhum domínio para filtrar.</p>';
      dom.summary.innerHTML =
        '<div class="summary-item"><strong>—</strong><span>classes</span></div>' +
        '<div class="summary-item"><strong>—</strong><span>arestas</span></div>' +
        '<div class="summary-item"><strong>—</strong><span>objetos</span></div>';
      dom.elapsed.textContent = "";
      dom.graphWarnings.innerHTML =
        '<div class="error-box">' + escapeHtml(error.message) + "</div>";
      showToast("Falha na correlação: " + error.message);
    } finally {
      if (sequence === state.runSeq) {
        dom.runBtn.disabled = false;
        dom.runBtn.textContent = "Correlacionar sinais";
        dom.loadingOverlay.classList.add("hidden");
      }
    }
  }

  function bindEvents() {
    dom.runBtn.addEventListener("click", runSearch);
    dom.startQuery.addEventListener("keydown", function (event) {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        runSearch();
      }
    });
    dom.modeTabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        if (tab.dataset.mode === state.mode) return;
        setMode(tab.dataset.mode);
        renderGoalChips();
      });
    });
    dom.depth.addEventListener("input", function () {
      state.depth = Number(dom.depth.value);
      dom.depthValue.textContent = String(state.depth);
    });
    dom.goalsInput.addEventListener("input", function () {
      state.goals = parseGoals(dom.goalsInput.value);
      renderGoalChips();
    });
    dom.filterText.addEventListener("input", function () {
      state.filterText = dom.filterText.value;
      applyFilters();
    });
    dom.domainFilters.addEventListener("change", function (event) {
      const input = event.target.closest("input[data-domain]");
      if (!input) return;
      if (input.checked) state.hiddenDomains.delete(input.dataset.domain);
      else state.hiddenDomains.add(input.dataset.domain);
      applyFilters();
    });
    dom.clearFiltersBtn.addEventListener("click", function () {
      state.filterText = "";
      state.hiddenDomains.clear();
      dom.filterText.value = "";
      dom.domainFilters
        .querySelectorAll("input[data-domain]")
        .forEach(function (input) {
          input.checked = true;
        });
      applyFilters();
    });
    dom.fitBtn.addEventListener("click", function () {
      if (state.cy) state.cy.fit(undefined, 52);
    });
    dom.layoutBtn.addEventListener("click", function () {
      state.layoutIndex = (state.layoutIndex + 1) % LAYOUTS.length;
      runLayout(LAYOUTS[state.layoutIndex]);
      writeUrlState();
    });
    dom.pngBtn.addEventListener("click", function () {
      if (!state.cy) return;
      const uri = state.cy.png({
        full: true,
        scale: 2,
        bg: "#f8fafc",
        output: "base64uri",
      });
      const anchor = document.createElement("a");
      anchor.href = uri;
      anchor.download = "korrel8r-graph.png";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    });
    dom.rulesToggle.addEventListener("change", function () {
      state.showRules = dom.rulesToggle.checked;
      applyEdgeLabels();
    });
    dom.detailsPanel.addEventListener("click", function (event) {
      const actionTarget = event.target.closest("[data-action]");
      if (!actionTarget) return;
      const action = actionTarget.dataset.action;
      if (action === "close-details") {
        clearSelection();
      } else if (action === "more-objects") {
        if (!state.selected || state.selected.type !== "node") return;
        const query = actionTarget.dataset.query;
        const current = state.objectDisplayLimit.get(query) || 20;
        state.objectDisplayLimit.set(query, current + 20);
        renderObjectsArea(state.selected.node);
      }
    });
  }

  async function init() {
    dom.grafanaLink.href = GRAFANA_BASE;
    dom.startQuery.value = DEFAULT_QUERY;
    dom.goalsInput.value = DEFAULT_GOALS.join(", ");
    state.goals = DEFAULT_GOALS.slice();
    renderPresets();
    renderGoalChips();
    readUrlState();
    dom.depthValue.textContent = String(state.depth);
    dom.detailsPanel.classList.add("is-empty");
    bindEvents();
    await checkApi();
    runSearch();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
