"""Génère grafana/dashboards/leviathan.json (lancer : python grafana/build_dashboard.py)."""
import json
from pathlib import Path

DS = {"type": "frser-sqlite-datasource", "uid": "mlops-sqlite"}
RED, GREEN, GREY, AMBER = "#d61019", "#2e7d32", "#59626e", "#e8a33d"
_pid = [0]


def panel(title, typ, sql, x, y, w, h, time_cols=None, fmt="table", options=None, defaults=None, overrides=None):
    _pid[0] += 1
    target = {"datasource": DS, "refId": "A", "queryText": sql, "rawQueryText": sql, "queryType": fmt}
    if time_cols:
        target["timeColumns"] = time_cols
    return {"id": _pid[0], "title": title, "type": typ, "datasource": DS,
            "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": [target], "options": options or {},
            "fieldConfig": {"defaults": defaults or {}, "overrides": overrides or []}}


def row(title, y):
    """Bandeau de séparation entre deux sections du tableau de bord."""
    _pid[0] += 1
    return {"id": _pid[0], "title": title, "type": "row", "collapsed": False, "panels": [],
            "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}}


def stat(title, sql, x, unit=None, steps=None, decimals=None, y=0, w=4, h=4):
    d = {"color": {"mode": "thresholds"},
         "thresholds": {"mode": "absolute", "steps": steps or [{"color": GREY, "value": None}]}}
    if unit:
        d["unit"] = unit
    if decimals is not None:
        d["decimals"] = decimals
    return panel(title, "stat", sql, x, y, w, h, defaults=d,
                 options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "/.*/", "values": False},
                          "colorMode": "value", "graphMode": "none", "textMode": "value"})


PCT = {"min": 0, "max": 1, "unit": "percentunit", "decimals": 1}
F1_BY_ATTR = "\nUNION ALL ".join(
    f"SELECT '{a}' AS attribut, json_extract(metrics_json,'$.f1_{a}') AS f1 FROM models WHERE is_champion=1"
    for a in ["scale_type", "dorsal_type", "wing_type", "pelvic_type", "tail_type", "eye_type", "has_teeth"])

panels = [
    stat("Champion — F1 macro moyen (val)", "SELECT val_mean_f1 AS f1 FROM models WHERE is_champion=1", 0,
         unit="percentunit", decimals=1),
    stat("Champion — architecture", "SELECT architecture FROM models WHERE is_champion=1", 4),
    stat("Lots traités", "SELECT COUNT(*) AS n FROM lots", 8),
    stat("Images en base", "SELECT COUNT(*) AS n FROM images", 12),
    stat("Annotations demandées au prof",
         "SELECT COUNT(*) AS n FROM annotation_requests WHERE status='pending'", 16,
         steps=[{"color": GREY, "value": None}, {"color": AMBER, "value": 1}]),
    stat("Alertes drift", "SELECT COUNT(*) AS n FROM alerts WHERE kind='data_drift' AND acknowledged=0", 20,
         steps=[{"color": GREEN, "value": None}, {"color": RED, "value": 1}]),
    panel("Lots", "table", """SELECT l.name AS lot, l.status, l.n_images AS images, l.n_labeled AS etiquetees,
  (SELECT COUNT(*) FROM semantic_comparisons c WHERE c.lot=l.name AND c.is_novel=1) AS nouvelles,
  (SELECT ROUND(AVG(c.max_similarity),3) FROM semantic_comparisons c WHERE c.lot=l.name) AS sim_moy_An,
  (SELECT d.drift_share FROM drift_reports d WHERE d.lot=l.name ORDER BY d.id DESC LIMIT 1) AS part_colonnes_drift,
  (SELECT d.dataset_drift FROM drift_reports d WHERE d.lot=l.name ORDER BY d.id DESC LIMIT 1) AS drift,
  l.updated_at AS maj
FROM lots l ORDER BY l.name""", 0, 4, 24, 7, overrides=[
        {"matcher": {"id": "byName", "options": "part_colonnes_drift"},
         "properties": [{"id": "unit", "value": "percentunit"}, {"id": "min", "value": 0}, {"id": "max", "value": 1},
                        {"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "basic"}},
                        {"id": "thresholds", "value": {"mode": "absolute", "steps": [
                            {"color": GREEN, "value": None}, {"color": RED, "value": 0.5}]}}]},
        {"matcher": {"id": "byName", "options": "drift"},
         "properties": [{"id": "mappings", "value": [{"type": "value", "options": {
             "0": {"text": "non", "color": GREEN}, "1": {"text": "DRIFT", "color": RED}}}]},
             {"id": "custom.cellOptions", "value": {"type": "color-text"}}]}]),
    panel("Candidats du dernier entraînement (val)", "barchart",
          """SELECT architecture, ROUND(val_mean_f1,4) AS f1_macro, ROUND(val_exact_match,4) AS exact_match
FROM models WHERE training_run_id=(SELECT MAX(training_run_id) FROM models) ORDER BY val_mean_f1 DESC""",
          0, 11, 12, 8, defaults=PCT,
          options={"xField": "architecture", "orientation": "horizontal", "showValue": "always",
                   "legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"}}),
    panel("Champion — F1 macro par attribut", "barchart", F1_BY_ATTR, 12, 11, 12, 8, defaults=PCT,
          options={"xField": "attribut", "orientation": "horizontal", "showValue": "always",
                   "legend": {"showLegend": False}}),
    panel("Evidently — part des colonnes en drift", "barchart",
          """SELECT lot, drift_share FROM drift_reports d
WHERE id=(SELECT MAX(id) FROM drift_reports d2 WHERE d2.lot=d.lot) ORDER BY lot""",
          0, 19, 12, 8, defaults={**PCT, "color": {"mode": "thresholds"}, "thresholds": {
              "mode": "absolute", "steps": [{"color": GREEN, "value": None}, {"color": RED, "value": 0.5}]}},
          options={"xField": "lot", "showValue": "always", "legend": {"showLegend": False}}),
    panel("Confiance moyenne du champion par lot", "barchart", """SELECT i.lot, ROUND(AVG(p.confidence),4) AS confiance
FROM predictions p JOIN images i ON i.id=p.image_id
WHERE p.model_id=(SELECT id FROM models WHERE is_champion=1) GROUP BY i.lot ORDER BY i.lot""",
          12, 19, 12, 8, defaults=PCT, options={"xField": "lot", "showValue": "always", "legend": {"showLegend": False}}),
    panel("Alertes drift", "table",
          "SELECT created_at AS date, lot, severity, message FROM alerts ORDER BY id DESC LIMIT 50", 0, 27, 12, 8),
    panel("Journal de la pipeline", "table",
          "SELECT created_at AS date, lot, step, status, substr(details,1,160) AS details "
          "FROM pipeline_events ORDER BY id DESC LIMIT 100", 12, 27, 12, 8),
]

# ---------------------------------------------------------------------------------------
# Journal de l'API (OpenTelemetry) — table api_logs, alimentée par app/core/telemetry.py.
# Toutes les requêtes filtrent sur les variables du tableau de bord : $fenetre, $severite,
# $route, $recherche (voir `templating` plus bas).
# ---------------------------------------------------------------------------------------
WINDOW = "ts >= datetime('now', '$fenetre')"
FILTERS = (f"{WINDOW} AND severity_number >= $severite AND COALESCE(http_route,'') LIKE '$route' "
           "AND body LIKE '%$recherche%'")

panels += [
    row("Journal de l'API (OpenTelemetry)", 35),
    stat("Requêtes API (fenêtre)", f"SELECT COUNT(*) AS n FROM api_logs WHERE {WINDOW} AND http_status IS NOT NULL",
         0, y=36),
    stat("Erreurs serveur (5xx)", f"SELECT COUNT(*) AS n FROM api_logs WHERE {WINDOW} AND http_status >= 500", 4,
         y=36, steps=[{"color": GREEN, "value": None}, {"color": RED, "value": 1}]),
    stat("Erreurs client (4xx)", f"SELECT COUNT(*) AS n FROM api_logs WHERE {WINDOW} AND http_status BETWEEN 400 AND 499",
         8, y=36, steps=[{"color": GREY, "value": None}, {"color": AMBER, "value": 1}]),
    stat("Latence moyenne", f"SELECT ROUND(AVG(duration_ms),1) AS ms FROM api_logs WHERE {WINDOW}", 12,
         y=36, unit="ms", decimals=1),
    stat("Latence p95", f"""SELECT ROUND(MAX(duration_ms),1) AS ms FROM (
  SELECT duration_ms FROM api_logs WHERE {WINDOW} AND duration_ms IS NOT NULL
  ORDER BY duration_ms LIMIT (SELECT MAX(1, CAST(COUNT(*)*0.95 AS INT)) FROM api_logs
                              WHERE {WINDOW} AND duration_ms IS NOT NULL))""", 16, y=36, unit="ms", decimals=1),
    stat("Dernier log reçu", f"SELECT MAX(ts) AS dernier FROM api_logs WHERE {WINDOW}", 20, y=36),

    panel("Trafic API par minute", "timeseries", f"""SELECT (strftime('%s', ts)/60)*60 AS time,
  SUM(http_status < 400) AS ok,
  SUM(http_status BETWEEN 400 AND 499) AS erreurs_client,
  SUM(http_status >= 500) AS erreurs_serveur
FROM api_logs WHERE {WINDOW} AND http_status IS NOT NULL AND COALESCE(http_route,'') LIKE '$route'
GROUP BY 1 ORDER BY 1""", 0, 40, 12, 8, time_cols=["time"], fmt="time series",
          defaults={"custom": {"fillOpacity": 25, "lineWidth": 1, "showPoints": "never",
                               "stacking": {"mode": "normal"}}, "min": 0},
          options={"legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"},
                   "tooltip": {"mode": "multi", "sort": "none"}},
          overrides=[{"matcher": {"id": "byName", "options": name},
                      "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]}
                     for name, color in (("ok", GREEN), ("erreurs_client", AMBER), ("erreurs_serveur", RED))]),

    panel("Latence moyenne par minute", "timeseries", f"""SELECT (strftime('%s', ts)/60)*60 AS time,
  ROUND(AVG(duration_ms),1) AS latence_moyenne, ROUND(MAX(duration_ms),1) AS latence_max
FROM api_logs WHERE {WINDOW} AND duration_ms IS NOT NULL AND COALESCE(http_route,'') LIKE '$route'
GROUP BY 1 ORDER BY 1""", 12, 40, 12, 8, time_cols=["time"], fmt="time series",
          defaults={"unit": "ms", "custom": {"fillOpacity": 10, "lineWidth": 1, "showPoints": "never"}, "min": 0},
          options={"legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"},
                   "tooltip": {"mode": "multi", "sort": "none"}}),

    panel("Routes les plus appelées", "table", f"""SELECT COALESCE(http_route,'—') AS route, http_method AS methode,
  COUNT(*) AS appels, SUM(http_status >= 400) AS erreurs,
  ROUND(AVG(duration_ms),1) AS latence_moy_ms, ROUND(MAX(duration_ms),1) AS latence_max_ms
FROM api_logs WHERE {WINDOW} AND http_status IS NOT NULL
GROUP BY route, methode ORDER BY appels DESC LIMIT 25""", 0, 48, 10, 9,
          overrides=[{"matcher": {"id": "byName", "options": "erreurs"},
                      "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                     {"id": "thresholds", "value": {"mode": "absolute", "steps": [
                                         {"color": GREY, "value": None}, {"color": RED, "value": 1}]}}]}]),

    panel("Dernières erreurs de l'API", "table", f"""SELECT ts AS date, severity AS niveau,
  COALESCE(http_method || ' ' || http_route, logger) AS source, substr(body,1,200) AS message, trace_id
FROM api_logs WHERE {WINDOW} AND severity_number >= 17 ORDER BY id DESC LIMIT 50""", 10, 48, 14, 9),

    panel("Journal de l'API — flux détaillé", "table", f"""SELECT ts AS date, severity AS niveau,
  http_method AS methode, http_route AS route, http_status AS statut, duration_ms AS ms,
  logger AS scope, body AS message, trace_id, attributes AS attributs
FROM api_logs WHERE {FILTERS} ORDER BY id DESC LIMIT 500""", 0, 57, 24, 14,
          options={"cellHeight": "sm", "footer": {"show": False}},
          overrides=[
              {"matcher": {"id": "byName", "options": "niveau"},
               "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
                              {"id": "mappings", "value": [{"type": "value", "options": {
                                  "DEBUG": {"color": GREY, "index": 0}, "INFO": {"color": GREEN, "index": 1},
                                  "WARNING": {"color": AMBER, "index": 2}, "ERROR": {"color": RED, "index": 3},
                                  "CRITICAL": {"color": RED, "index": 4}}}]},
                              {"id": "custom.width", "value": 90}]},
              {"matcher": {"id": "byName", "options": "statut"},
               "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
                              {"id": "thresholds", "value": {"mode": "absolute", "steps": [
                                  {"color": GREEN, "value": None}, {"color": AMBER, "value": 400},
                                  {"color": RED, "value": 500}]}},
                              {"id": "custom.width", "value": 80}]},
              {"matcher": {"id": "byName", "options": "ms"},
               "properties": [{"id": "unit", "value": "ms"}, {"id": "decimals", "value": 1},
                              {"id": "custom.width", "value": 90}]},
              {"matcher": {"id": "byName", "options": "date"}, "properties": [{"id": "custom.width", "value": 170}]},
              {"matcher": {"id": "byName", "options": "trace_id"},
               "properties": [{"id": "custom.width", "value": 170}]},
              {"matcher": {"id": "byName", "options": "message"},
               "properties": [{"id": "custom.cellOptions", "value": {"type": "auto", "wrapText": True}}]}]),
]

TEMPLATING = {"list": [
    {"name": "fenetre", "label": "Fenêtre", "type": "custom", "includeAll": False, "multi": False,
     "query": "-15 minutes : 15 min,-1 hours : 1 h,-6 hours : 6 h,-24 hours : 24 h,-7 days : 7 jours",
     "current": {"text": "24 h", "value": "-24 hours"},
     "options": [{"text": t, "value": v, "selected": v == "-24 hours"} for t, v in (
         ("15 min", "-15 minutes"), ("1 h", "-1 hours"), ("6 h", "-6 hours"),
         ("24 h", "-24 hours"), ("7 jours", "-7 days"))]},
    {"name": "severite", "label": "Niveau minimum", "type": "custom", "includeAll": False, "multi": False,
     "query": "0 : tout,9 : info et plus,13 : avertissements et plus,17 : erreurs seules",
     "current": {"text": "tout", "value": "0"},
     "options": [{"text": t, "value": v, "selected": v == "0"} for t, v in (
         ("tout", "0"), ("info et plus", "9"), ("avertissements et plus", "13"), ("erreurs seules", "17"))]},
    {"name": "route", "label": "Route", "type": "query", "datasource": DS, "includeAll": True, "multi": False,
     "allValue": "%", "refresh": 2, "current": {"text": "All", "value": "$__all"},
     "query": "SELECT DISTINCT http_route FROM api_logs WHERE http_route IS NOT NULL ORDER BY 1",
     "options": []},
    {"name": "recherche", "label": "Recherche", "type": "textbox", "query": "",
     "current": {"text": "", "value": ""}, "options": []},
]}

dashboard = {"uid": "leviathan", "title": "Léviathan — production & drift", "timezone": "browser",
             "refresh": "30s", "time": {"from": "now-7d", "to": "now"}, "schemaVersion": 39, "version": 1,
             "editable": True, "tags": ["mlops"], "panels": panels, "templating": TEMPLATING}

out = Path(__file__).parent / "dashboards" / "leviathan.json"
out.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"{out} ({len(panels)} panneaux)")
