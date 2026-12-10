/* DisasterRelief AI — React Command Center Dashboard */
(() => {
  const { useState, useEffect, useRef, useCallback } = React;
  const h = React.createElement;

  async function apiRequest(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  function formatTime(iso) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch {
      return "";
    }
  }

  function EmergencyMap({ data, onRoadStatusChange }) {
    const mapContainerRef = useRef(null);
    const mapRef = useRef(null);
    const layersRef = useRef(null);

    useEffect(() => {
      if (!mapContainerRef.current || mapRef.current || !window.L) return;
      const map = window.L.map(mapContainerRef.current, {
        center: [13.058, 80.235],
        zoom: 12,
        zoomControl: true,
      });
      window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 18,
      }).addTo(map);
      layersRef.current = window.L.layerGroup().addTo(map);
      mapRef.current = map;

      return () => {
        map.remove();
        mapRef.current = null;
      };
    }, []);

    useEffect(() => {
      if (!mapRef.current || !layersRef.current || !data || !window.L) return;
      const L = window.L;
      const group = layersRef.current;
      group.clearLayers();

      // 1. Road network edges with interactive hazard toggle popups
      (data.roads || []).forEach((road) => {
        const isFlooded = road.status === "flooded";
        const isBlocked = road.status === "blocked";
        const color = isFlooded ? "#ef4444" : isBlocked ? "#f59e0b" : "#475569";
        const line = L.polyline(
          [
            [road.from_lat, road.from_lon],
            [road.to_lat, road.to_lon],
          ],
          {
            color,
            weight: isFlooded || isBlocked ? 5 : 3,
            opacity: isFlooded || isBlocked ? 0.92 : 0.6,
            dashArray: isFlooded || isBlocked ? "7, 7" : null,
          }
        );

        const popupEl = document.createElement("div");
        popupEl.style.minWidth = "210px";
        popupEl.style.color = "#0f172a";
        popupEl.innerHTML = `
          <div style="font-weight:700;margin-bottom:4px;">${road.name} (${road.id})</div>
          <div style="font-size:12px;margin-bottom:6px;">
            Status: <strong>${road.status.toUpperCase()}</strong> • ${road.distance_km} km
            ${road.hazard_note ? `<div style="color:#b91c1c;margin-top:3px;">${road.hazard_note}</div>` : ""}
          </div>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">
            <button data-st="open" style="padding:3px 7px;cursor:pointer;">Open</button>
            <button data-st="flooded" style="padding:3px 7px;cursor:pointer;background:#fee2e2;border:1px solid #ef4444;">Mark Flooded</button>
            <button data-st="blocked" style="padding:3px 7px;cursor:pointer;background:#fef3c7;border:1px solid #f59e0b;">Mark Blocked</button>
          </div>
        `;
        popupEl.querySelectorAll("button").forEach((btn) => {
          btn.addEventListener("click", () => {
            onRoadStatusChange(road.id, btn.getAttribute("data-st"));
            mapRef.current.closePopup();
          });
        });
        line.bindPopup(popupEl);
        line.addTo(group);
      });

      // 2. Calculated safe routes for pending & active orders
      (data.orders || [])
        .filter((o) => o.approval_status === "pending_approval" || o.approval_status === "in_transit")
        .forEach((order) => {
          if (!order.route_coords || order.route_coords.length < 2) return;
          const active = order.approval_status === "in_transit";
          L.polyline(order.route_coords, {
            color: active ? "#10b981" : "#38bdf8",
            weight: active ? 6 : 4,
            opacity: 0.9,
            dashArray: active ? null : "4, 8",
          })
            .bindTooltip(`${order.id} (${order.approval_status.replace("_", " ")}) • ${order.distance_km} km`)
            .addTo(group);
        });

      // 3. Zones (Hospitals, Relief Camps) & Warehouses
      (data.zones || [])
        .filter((z) => z.zone_type !== "junction")
        .forEach((z) => {
          let fill = "#3b82f6";
          let radius = 8;
          if (z.zone_type === "hospital") {
            fill = "#f43f5e";
            radius = 9;
          } else if (z.zone_type === "relief_camp") {
            fill = z.severity === "critical" ? "#f97316" : "#f59e0b";
            radius = 9;
          }
          L.circleMarker([z.lat, z.lon], {
            radius,
            color: "#ffffff",
            weight: 2,
            fillColor: fill,
            fillOpacity: 0.95,
          })
            .bindPopup(
              `<div style="color:#0f172a;">
                <strong>${z.name}</strong><br/>
                Type: ${z.zone_type.replace("_", " ")}<br/>
                Severity: ${z.severity.toUpperCase()}<br/>
                ${z.population ? `People Affected: ${z.population}<br/>` : ""}
                ${z.critical_medical_need ? `<span style="color:#be123c;font-weight:700;">Critical Medical Priority</span>` : ""}
              </div>`
            )
            .bindTooltip(z.name, { direction: "top" })
            .addTo(group);
        });

      // 4. Emergency Vehicles (live GPS markers)
      (data.vehicles || []).forEach((v) => {
        const color =
          v.status === "en_route"
            ? "#10b981"
            : v.status === "reserved"
            ? "#38bdf8"
            : "#cbd5e1";
        L.circleMarker([v.lat, v.lon], {
          radius: v.status === "en_route" ? 8 : 6,
          color: "#090e1a",
          weight: 2,
          fillColor: color,
          fillOpacity: 1,
        })
          .bindTooltip(`${v.callsign} [${v.status.toUpperCase()}]${v.eta_minutes ? ` ETA ${v.eta_minutes}m` : ""}`)
          .addTo(group);
      });
    }, [data, onRoadStatusChange]);

    return h(
      "div",
      { className: "panel" },
      h(
        "div",
        { className: "panel-header" },
        h("h2", { className: "panel-title" }, "Interactive OpenStreetMap Emergency Map"),
        h("span", { className: "muted" }, "Click any road segment to toggle flood / blockage hazards")
      ),
      h("div", { ref: mapContainerRef, className: "map-wrap" }),
      h(
        "div",
        { className: "map-legend" },
        h("span", { className: "legend-item" }, h("span", { className: "dot", style: { background: "#3b82f6" } }), "Warehouse"),
        h("span", { className: "legend-item" }, h("span", { className: "dot", style: { background: "#f43f5e" } }), "Hospital (Medical Priority)"),
        h("span", { className: "legend-item" }, h("span", { className: "dot", style: { background: "#f59e0b" } }), "Relief Camp"),
        h("span", { className: "legend-item" }, h("span", { className: "dot", style: { background: "#10b981" } }), "En-Route Vehicle / Active Safe Route"),
        h("span", { className: "legend-item" }, h("span", { className: "dot", style: { background: "#ef4444" } }), "Flooded / Blocked Road")
      )
    );
  }

  function App() {
    const [data, setData] = useState(null);
    const [wsConnected, setWsConnected] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [operatorName, setOperatorName] = useState("Cmdr. A. Rao");
    const [leftTab, setLeftTab] = useState("alerts"); // alerts | roads
    const [feedTab, setFeedTab] = useState("agents"); // agents | audit | notifications

    const fetchDashboard = useCallback(async () => {
      try {
        const snap = await apiRequest("/api/dashboard");
        setData(snap);
        setError("");
      } catch (err) {
        setError(err.message);
      }
    }, []);

    useEffect(() => {
      fetchDashboard();
      let ws;
      let retryTimer;

      const connectWs = () => {
        const proto = window.location.protocol === "https:" ? "wss" : "ws";
        ws = new WebSocket(`${proto}://${window.location.host}/ws/live`);
        ws.onopen = () => setWsConnected(true);
        ws.onmessage = (evt) => {
          try {
            const payload = JSON.parse(evt.data);
            setData(payload);
          } catch {
            // ignore malformed frame
          }
        };
        ws.onclose = () => {
          setWsConnected(false);
          retryTimer = setTimeout(connectWs, 3000);
        };
      };

      connectWs();
      return () => {
        clearTimeout(retryTimer);
        if (ws) ws.close();
      };
    }, [fetchDashboard]);

    const runAction = useCallback(async (fn) => {
      setBusy(true);
      setError("");
      try {
        const res = await fn();
        if (res && res.dashboard) {
          setData(res.dashboard);
        } else {
          await fetchDashboard();
        }
      } catch (err) {
        setError(err.message);
      } finally {
        setBusy(false);
      }
    }, [fetchDashboard]);

    const handleRoadStatusChange = useCallback(
      (roadId, status) => {
        runAction(() =>
          apiRequest(`/api/roads/${roadId}`, {
            method: "PATCH",
            body: JSON.stringify({
              status,
              verified_hazard: status !== "open",
              hazard_note: status === "open" ? "" : `Operator verified ${status} hazard`,
            }),
          })
        );
      },
      [runAction]
    );

    if (!data) {
      return h(
        "div",
        { style: { padding: "40px", textAlign: "center", color: "#93a4c7" } },
        error ? `Error loading command center: ${error}` : "Connecting to DisasterRelief AI Command Center..."
      );
    }

    const sys = data.system || {};
    const analytics = data.analytics || {};
    const pendingOrders = (data.orders || []).filter((o) => o.approval_status === "pending_approval");
    const activeOrders = (data.orders || []).filter((o) => o.approval_status === "in_transit" || o.approval_status === "delivered");

    return h(
      "div",
      { className: "app-shell" },
      // Top Navigation & Action Bar
      h(
        "header",
        { className: "topbar" },
        h(
          "div",
          { className: "brand" },
          h("div", { className: "brand-icon" }, "DR"),
          h(
            "div",
            null,
            h("h1", null, "DisasterRelief AI"),
            h("div", { className: "brand-sub" }, "Multi-Agent Emergency Supply Chain & Dispatch Command Center")
          )
        ),
        h(
          "div",
          { className: "status-pills" },
          h(
            "span",
            { className: `pill ${sys.offline_backup_mode ? "backup" : "live"}` },
            sys.offline_backup_mode
              ? `BACKUP COMMS: ${sys.active_channel}`
              : wsConnected
              ? "LIVE WS CONNECTED"
              : "RECONNECTING..."
          ),
          h(
            "span",
            { className: "pill weather" },
            `${sys.weather_condition} • ${sys.rainfall_mm_hr} mm/hr • ${sys.wind_kmh} km/h`
          )
        ),
        h(
          "div",
          { className: "controls-bar" },
          h(
            "button",
            {
              className: "btn btn-danger",
              disabled: busy,
              onClick: () =>
                runAction(() =>
                  apiRequest("/api/workflows/trigger", {
                    method: "POST",
                    body: JSON.stringify({
                      disaster_type: "flood",
                      severity: "critical",
                      rainfall_mm_hr: 82.0,
                      wind_kmh: 74.0,
                    }),
                  })
                ),
            },
            "Trigger Flood Surge"
          ),
          h(
            "button",
            {
              className: "btn btn-warning",
              disabled: busy,
              onClick: () =>
                runAction(() =>
                  apiRequest("/api/workflows/trigger", {
                    method: "POST",
                    body: JSON.stringify({
                      disaster_type: "cyclone",
                      severity: "severe",
                      rainfall_mm_hr: 96.0,
                      wind_kmh: 128.0,
                    }),
                  })
                ),
            },
            "Simulate Cyclone"
          ),
          h(
            "button",
            {
              className: "btn btn-primary",
              disabled: busy,
              onClick: () =>
                runAction(() =>
                  apiRequest("/api/system/offline-mode", {
                    method: "POST",
                    body: JSON.stringify({ offline_backup_mode: !sys.offline_backup_mode }),
                  })
                ),
            },
            sys.offline_backup_mode ? "Restore Primary Net" : "Simulate Offline Comms"
          ),
          h(
            "button",
            {
              className: "btn",
              disabled: busy,
              onClick: () => runAction(() => apiRequest("/api/simulation/tick", { method: "POST" })),
            },
            "Step Fleet"
          ),
          h(
            "button",
            {
              className: "btn",
              disabled: busy,
              onClick: () => runAction(() => apiRequest("/api/simulation/reset", { method: "POST" })),
            },
            "Reset Scenario"
          )
        )
      ),

      sys.offline_backup_mode &&
        h(
          "div",
          { className: "offline-banner" },
          h("span", null, "INTERNET FAILOVER ACTIVE — Notification Agent switched to LoRa Mesh & Satellite SMS Backup Channel."),
          h("span", null, "Zero packet loss for critical dispatch orders")
        ),

      error &&
        h(
          "div",
          { className: "offline-banner", style: { background: "rgba(239, 68, 68, 0.2)", color: "#fecaca" } },
          h("span", null, `Operation Alert: ${error}`),
          h("button", { className: "btn", onClick: () => setError("") }, "Dismiss")
        ),

      h(
        "main",
        { className: "main-content" },
        // KPI Analytics Strip
        h(
          "section",
          { className: "kpi-grid" },
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Pending Human Approval"),
            h("div", { className: "kpi-value", style: { color: "#fcd34d" } }, analytics.pending_approval),
            h("div", { className: "kpi-sub" }, "Safety gate active")
          ),
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Active In-Transit"),
            h("div", { className: "kpi-value", style: { color: "#38bdf8" } }, analytics.in_transit),
            h("div", { className: "kpi-sub" }, "Live GPS telemetry")
          ),
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Delivered Relief"),
            h("div", { className: "kpi-value", style: { color: "#34d399" } }, analytics.delivered),
            h("div", { className: "kpi-sub" }, "Confirmed arrivals")
          ),
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Critical Medical"),
            h("div", { className: "kpi-value", style: { color: "#fda4af" } }, analytics.critical_medical_orders),
            h("div", { className: "kpi-sub" }, "Priority hospital triage")
          ),
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Available Fleet"),
            h("div", { className: "kpi-value" }, `${analytics.available_vehicles}/${analytics.total_vehicles}`),
            h("div", { className: "kpi-sub" }, "Ready vehicles")
          ),
          h(
            "div",
            { className: "kpi-card" },
            h("div", { className: "kpi-label" }, "Verified Hazards / Restocks"),
            h("div", { className: "kpi-value", style: { color: "#f87171" } }, `${analytics.hazard_roads} / ${analytics.open_restocks}`),
            h("div", { className: "kpi-sub" }, "Blocked roads / Low stock")
          )
        ),

        // Map + Pending Dispatch Approvals
        h(
          "section",
          { className: "dashboard-grid" },
          h(EmergencyMap, { data, onRoadStatusChange: handleRoadStatusChange }),

          h(
            "div",
            { className: "panel" },
            h(
              "div",
              { className: "panel-header" },
              h("h2", { className: "panel-title" }, `Human Approval Queue (${pendingOrders.length})`),
              h("input", {
                className: "operator-input",
                value: operatorName,
                onChange: (e) => setOperatorName(e.target.value),
                placeholder: "Operator Name",
                title: "Authorized Operator Name for Audit Log",
              })
            ),
            h(
              "div",
              { className: "panel-body scroll-body", style: { maxHeight: "430px" } },
              pendingOrders.length === 0
                ? h("div", { className: "muted" }, "No pending relief orders. Trigger a disaster scenario to run the multi-agent pipeline.")
                : h(
                    "div",
                    { className: "card-list" },
                    pendingOrders.map((order) =>
                      h(
                        "div",
                        {
                          key: order.id,
                          className: `item-card ${order.priority === "critical_medical" ? "critical-medical" : ""}`,
                        },
                        h(
                          "div",
                          { className: "item-row" },
                          h("strong", null, `${order.id} • ${order.target_zone_name}`),
                          h(
                            "span",
                            {
                              className: `badge ${
                                order.priority === "critical_medical"
                                  ? "badge-critical"
                                  : order.priority === "high"
                                  ? "badge-high"
                                  : "badge-standard"
                              }`,
                            },
                            order.priority.replace("_", " ")
                          )
                        ),
                        h(
                          "div",
                          { className: "muted", style: { marginTop: "4px" } },
                          `${order.quantity} ${order.supply_category.toUpperCase()} from ${order.warehouse_id} • Vehicle ${order.vehicle_id} • ${order.distance_km} km (ETA ${order.eta_minutes} min)`
                        ),
                        h("div", { style: { fontSize: "12px", marginTop: "6px", color: "#cbd5e1" } }, order.rationale),
                        h(
                          "div",
                          { style: { display: "flex", gap: "8px", marginTop: "10px" } },
                          h(
                            "button",
                            {
                              className: "btn btn-success",
                              disabled: busy,
                              onClick: () =>
                                runAction(() =>
                                  apiRequest(`/api/orders/${order.id}/approve`, {
                                    method: "POST",
                                    body: JSON.stringify({ operator_name: operatorName }),
                                  })
                                ),
                            },
                            "Approve & Dispatch"
                          ),
                          h(
                            "button",
                            {
                              className: "btn btn-danger",
                              disabled: busy,
                              onClick: () =>
                                runAction(() =>
                                  apiRequest(`/api/orders/${order.id}/reject`, {
                                    method: "POST",
                                    body: JSON.stringify({
                                      operator_name: operatorName,
                                      reason: "Operator held dispatch for field verification",
                                    }),
                                  })
                                ),
                            },
                            "Hold / Reject"
                          )
                        )
                      )
                    )
                  ),

              activeOrders.length > 0 &&
                h(
                  "div",
                  { style: { marginTop: "16px" } },
                  h("div", { className: "kpi-label", style: { marginBottom: "8px" } }, "Active & Completed Deliveries"),
                  h(
                    "div",
                    { className: "card-list" },
                    activeOrders.slice(0, 6).map((o) =>
                      h(
                        "div",
                        { key: o.id, className: "item-card" },
                        h(
                          "div",
                          { className: "item-row" },
                          h("span", { style: { fontWeight: 600, fontSize: "12px" } }, `${o.id} -> ${o.target_zone_name}`),
                          h(
                            "span",
                            { className: `badge ${o.approval_status === "delivered" ? "badge-success" : "badge-info"}` },
                            o.approval_status.replace("_", " ")
                          )
                        ),
                        h(
                          "div",
                          { className: "muted" },
                          `${o.quantity} ${o.supply_category} • ${o.vehicle_id} • Approved by ${o.approved_by || "Operator"}`
                        )
                      )
                    )
                  )
                )
            )
          )
        ),

        // Bottom 3-Column Operations Grid
        h(
          "section",
          { className: "bottom-grid" },
          // Panel 1: Live Disaster Alerts & Verified Road Hazards
          h(
            "div",
            { className: "panel" },
            h(
              "div",
              { className: "panel-header" },
              h("h2", { className: "panel-title" }, leftTab === "alerts" ? "Live Disaster Alerts" : "Verified Road Hazards"),
              h(
                "div",
                { className: "tab-group" },
                h(
                  "button",
                  { className: `tab-btn ${leftTab === "alerts" ? "active" : ""}`, onClick: () => setLeftTab("alerts") },
                  "Alerts"
                ),
                h(
                  "button",
                  { className: `tab-btn ${leftTab === "roads" ? "active" : ""}`, onClick: () => setLeftTab("roads") },
                  "Roads"
                )
              )
            ),
            h(
              "div",
              { className: "panel-body scroll-body" },
              leftTab === "alerts"
                ? h(
                    "div",
                    { className: "card-list" },
                    (data.alerts || []).map((a) =>
                      h(
                        "div",
                        { key: a.id, className: "item-card" },
                        h(
                          "div",
                          { className: "item-row" },
                          h("strong", { style: { fontSize: "13px" } }, a.title),
                          h("span", { className: `badge badge-${a.severity === "critical" ? "critical" : "warning"}` }, a.severity)
                        ),
                        h("div", { className: "muted", style: { marginTop: "4px" } }, a.description),
                        h("div", { className: "muted", style: { marginTop: "4px", fontSize: "11px" } }, `Issued: ${formatTime(a.created_at)}`)
                      )
                    )
                  )
                : h(
                    "table",
                    null,
                    h("thead", null, h("tr", null, h("th", null, "Corridor"), h("th", null, "Status"), h("th", null, "Action"))),
                    h(
                      "tbody",
                      null,
                      (data.roads || []).map((r) =>
                        h(
                          "tr",
                          { key: r.id },
                          h("td", null, h("div", { style: { fontWeight: 600 } }, r.name), h("div", { className: "muted" }, `${r.id} • ${r.distance_km} km`)),
                          h(
                            "td",
                            null,
                            h(
                              "span",
                              {
                                className: `badge ${
                                  r.status === "flooded" ? "badge-critical" : r.status === "blocked" ? "badge-warning" : "badge-success"
                                }`,
                              },
                              r.status
                            )
                          ),
                          h(
                            "td",
                            null,
                            r.status === "open"
                              ? h("button", { className: "btn btn-danger", onClick: () => handleRoadStatusChange(r.id, "flooded") }, "Flood")
                              : h("button", { className: "btn btn-success", onClick: () => handleRoadStatusChange(r.id, "open") }, "Reopen")
                          )
                        )
                      )
                    )
                  )
            )
          ),

          // Panel 2: Vehicle Tracking & Warehouse Inventory
          h(
            "div",
            { className: "panel" },
            h("div", { className: "panel-header" }, h("h2", { className: "panel-title" }, "Fleet GPS & Warehouse Inventory")),
            h(
              "div",
              { className: "panel-body scroll-body" },
              h("div", { className: "kpi-label", style: { marginBottom: "6px" } }, "Emergency Vehicles"),
              h(
                "table",
                null,
                h("thead", null, h("tr", null, h("th", null, "Vehicle"), h("th", null, "Status"), h("th", null, "ETA / Progress"))),
                h(
                  "tbody",
                  null,
                  (data.vehicles || []).map((v) =>
                    h(
                      "tr",
                      { key: v.id },
                      h("td", null, h("div", { style: { fontWeight: 600 } }, v.callsign), h("div", { className: "muted" }, `${v.id} • Cap ${v.capacity}`)),
                      h(
                        "td",
                        null,
                        h(
                          "span",
                          {
                            className: `badge ${
                              v.status === "en_route" ? "badge-success" : v.status === "reserved" ? "badge-info" : "badge-standard"
                            }`,
                          },
                          v.status.replace("_", " ")
                        )
                      ),
                      h(
                        "td",
                        null,
                        v.status === "en_route"
                          ? h(
                              "div",
                              null,
                              h("div", { className: "muted" }, `${v.eta_minutes} min (${Math.round(v.route_progress * 100)}%)`),
                              h(
                                "div",
                                { className: "progress-track" },
                                h("div", {
                                  className: "progress-fill",
                                  style: { width: `${Math.round(v.route_progress * 100)}%`, background: "#10b981" },
                                })
                              )
                            )
                          : h("span", { className: "muted" }, v.home_warehouse_id)
                      )
                    )
                  )
                )
              ),
              h("div", { className: "kpi-label", style: { marginTop: "14px", marginBottom: "6px" } }, "Warehouse Stock & Restock Alerts"),
              (data.warehouses || []).map((w) =>
                h(
                  "div",
                  { key: w.id, className: "item-card", style: { marginBottom: "8px" } },
                  h("strong", { style: { fontSize: "12px" } }, `${w.name} (${w.id})`),
                  w.items.map((item) =>
                    h(
                      "div",
                      { key: item.id, style: { marginTop: "6px" } },
                      h(
                        "div",
                        { className: "item-row", style: { fontSize: "11px" } },
                        h("span", null, `${item.item_name}`),
                        h(
                          "span",
                          { style: { color: item.low_stock ? "#fca5a5" : "#93a4c7", fontWeight: 700 } },
                          `${item.quantity} ${item.unit}${item.low_stock ? " (LOW)" : ""}`
                        )
                      ),
                      h(
                        "div",
                        { className: "progress-track" },
                        h("div", {
                          className: "progress-fill",
                          style: {
                            width: `${Math.min(100, Math.round((item.quantity / (item.min_threshold * 4)) * 100))}%`,
                            background: item.low_stock ? "#ef4444" : "#38bdf8",
                          },
                        })
                      )
                    )
                  )
                )
              ),
              (data.restock_requests || [])
                .filter((r) => r.status === "open")
                .map((req) =>
                  h(
                    "div",
                    { key: req.id, className: "item-card", style: { marginTop: "6px", borderColor: "rgba(245, 158, 11, 0.5)" } },
                    h(
                      "div",
                      { className: "item-row" },
                      h("span", { style: { fontSize: "12px", fontWeight: 700, color: "#fcd34d" } }, `Restock: +${req.requested_qty} ${req.category} @ ${req.warehouse_id}`),
                      h(
                        "button",
                        {
                          className: "btn btn-warning",
                          disabled: busy,
                          onClick: () => runAction(() => apiRequest(`/api/inventory/restock/${req.id}/fulfill`, { method: "POST" })),
                        },
                        "Fulfill"
                      )
                    ),
                    h("div", { className: "muted", style: { marginTop: "3px" } }, req.reason)
                  )
                )
            )
          ),

          // Panel 3: AI Agent Activity, Audit Logs & Backup Comms Log
          h(
            "div",
            { className: "panel" },
            h(
              "div",
              { className: "panel-header" },
              h(
                "h2",
                { className: "panel-title" },
                feedTab === "agents" ? "AI Agent Activity" : feedTab === "audit" ? "Decision Audit Log" : "Notification & Backup Log"
              ),
              h(
                "div",
                { className: "tab-group" },
                h("button", { className: `tab-btn ${feedTab === "agents" ? "active" : ""}`, onClick: () => setFeedTab("agents") }, "Agents"),
                h("button", { className: `tab-btn ${feedTab === "audit" ? "active" : ""}`, onClick: () => setFeedTab("audit") }, "Audit"),
                h("button", { className: `tab-btn ${feedTab === "notifications" ? "active" : ""}`, onClick: () => setFeedTab("notifications") }, "Comms")
              )
            ),
            h(
              "div",
              { className: "panel-body scroll-body" },
              feedTab === "agents" &&
                h(
                  "div",
                  { className: "card-list" },
                  (data.agent_events || []).map((ev) =>
                    h(
                      "div",
                      { key: ev.id, className: "item-card" },
                      h(
                        "div",
                        { className: "item-row" },
                        h("strong", { style: { fontSize: "12px", color: "#7dd3fc" } }, ev.agent_name),
                        h("span", { className: `badge badge-${ev.severity === "critical" ? "critical" : ev.severity}` }, ev.stage)
                      ),
                      h("div", { style: { fontSize: "12px", marginTop: "4px" } }, ev.message),
                      h("div", { className: "muted", style: { fontSize: "10px", marginTop: "3px" } }, formatTime(ev.created_at))
                    )
                  )
                ),
              feedTab === "audit" &&
                h(
                  "div",
                  { className: "card-list" },
                  (data.audit_logs || []).map((log) =>
                    h(
                      "div",
                      { key: log.id, className: "item-card" },
                      h(
                        "div",
                        { className: "item-row" },
                        h("strong", { style: { fontSize: "12px" } }, `${log.actor} • ${log.action}`),
                        h("span", { className: "muted" }, formatTime(log.created_at))
                      ),
                      h("div", { className: "muted", style: { marginTop: "3px" } }, `${log.entity_type} (${log.entity_id}): ${log.details}`)
                    )
                  )
                ),
              feedTab === "notifications" &&
                h(
                  "div",
                  { className: "card-list" },
                  (data.notifications || []).map((n) =>
                    h(
                      "div",
                      { key: n.id, className: "item-card" },
                      h(
                        "div",
                        { className: "item-row" },
                        h("strong", { style: { fontSize: "12px" } }, n.channel),
                        h(
                          "span",
                          { className: `badge ${n.delivery_status === "delivered_backup" ? "badge-warning" : "badge-success"}` },
                          n.delivery_status
                        )
                      ),
                      h("div", { style: { fontSize: "12px", marginTop: "4px" } }, `${n.recipient}: ${n.message}`),
                      h("div", { className: "muted", style: { fontSize: "10px", marginTop: "3px" } }, formatTime(n.created_at))
                    )
                  )
                )
            )
          )
        )
      )
    );
  }

  ReactDOM.createRoot(document.getElementById("root")).render(h(App));
})();
