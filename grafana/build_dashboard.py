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


def stat(title, sql, x, unit=None, steps=None, decimals=None):
    d = {"color": {"mode": "thresholds"},
         "thresholds": {"mode": "absolute", "steps": steps or [{"color": GREY, "value": None}]}}
    if unit:
        d["unit"] = unit
    if decimals is not None:
        d["decimals"] = decimals
    return panel(title, "stat", sql, x, 0, 4, 4, defaults=d,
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

dashboard = {"uid": "leviathan", "title": "Léviathan — production & drift", "timezone": "browser",
             "refresh": "30s", "time": {"from": "now-7d", "to": "now"}, "schemaVersion": 39, "version": 1,
             "editable": True, "tags": ["mlops"], "panels": panels}

out = Path(__file__).parent / "dashboards" / "leviathan.json"
out.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False))
print(f"{out} ({len(panels)} panneaux)")
