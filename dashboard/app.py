"""PhysioSense monitoring dashboard. Run with Streamlit from the repository root."""
import csv
from datetime import timedelta
from html import escape
from io import StringIO
import os
from pathlib import Path
import re
import sqlite3
from uuid import UUID, uuid4

import httpx
import plotly.graph_objects as go
import streamlit as st

import storage
from telemetry import (
    METRICS, REFERENCE, SCENARIOS, demo_history, demo_reading, iso, latest, now,
    parse_time, post_legacy_feedback, validate_url,
)

st.set_page_config(page_title="PhysioSense", layout="wide",
                   initial_sidebar_state="auto", menu_items={"About": "PhysioSense monitoring dashboard"})
st.html(f"<style>{Path(__file__).with_name('style.css').read_text(encoding='utf-8')}</style>")

S = st.session_state
MODES = ("Demo", "Live")
VIEWS = ("Overview", "Sensor stream", "Baseline", "History", "Feedback")
DEFAULT_SETTINGS = {"url": os.getenv("PHYSIOSENSE_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/"),
                    "protocol": "MDP", "token": "", "device_id": ""}
SERVER_TOKEN = os.getenv("PHYSIOSENSE_BACKEND_TOKEN", "")
FEEDBACK = ("Matches how I feel", "I feel relaxed", "I’m physically active", "I feel stressed")
PLOT_SURFACE, PLOT_GRID, PLOT_TEXT = "#f9f9fb", "#ddd7e8", "#5d5869"
COLORS = {"heart_rate": "#55466d", "temperature": "#79597e", "motion": "#63567f", "eda": "#4e4760"}


def html(markup):
    st.html(markup)


def wordmark():
    html('<div class="wordmark"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i>'
         '<i></i></span><span>PhysioSense</span></div>')


def format_metric(reading, key):
    value = (reading or {}).get(key)
    return f"{value:.{METRICS[key][2]}f}" if value is not None else "—"


def clock(value, pattern="%H:%M:%S UTC"):
    parsed = parse_time(value)
    return parsed.strftime(pattern) if parsed else "—"


def enter(name, owner):
    S.user = {"name": name, "owner": owner}
    S.mode = "Live" if SERVER_TOKEN and not owner.startswith("demo-") else "Demo"
    st.rerun()


def connection_token(settings):
    if settings["token"]:
        return settings["token"]
    if settings["protocol"] == "MDP" and settings["url"] == DEFAULT_SETTINGS["url"]:
        return SERVER_TOKEN
    return ""


def auth_screen():
    html("<style>[data-testid='stSidebar'],[data-testid='stSidebarCollapsedControl']{display:none}</style>")
    with st.container(key="auth-shell"):
        visual, form = st.columns([1.05, 1], gap="large")
        with visual, st.container(key="auth-visual"):
            wordmark()
            html("""
            <div class="auth-story">
              <h1>Wearable<br>monitoring.</h1>
              <p>Heart rate, temperature, movement and skin conductance in one workspace.</p>
              <div class="signal-visual" aria-hidden="true">
                """ + "".join(f'<i style="--bar:{height}%"></i>' for height in
                              [20, 25, 17, 30, 23, 37, 44, 27, 20, 53, 75, 100, 58, 30,
                               34, 26, 21, 32, 42, 32, 53, 68, 45, 38, 26, 31, 23, 35]) + """
              </div>
            </div>
            """)
        with form, st.container(key="auth-form"):
            st.markdown("## Your workspace")
            st.caption("Sign in to monitor a device or explore with demo data.")
            action = st.segmented_control("Account access", ["Sign in", "Create account", "Reset password"],
                                          default="Sign in", label_visibility="collapsed") or "Sign in"
            with st.form(f"auth-{action}", border=False):
                name = st.text_input("Name", max_chars=80) if action == "Create account" else ""
                email = st.text_input("Email address", max_chars=254).strip().lower()
                recovery = st.text_input("Recovery code", type="password") if action == "Reset password" else ""
                password = st.text_input("Password" if action == "Sign in" else "New password",
                                         type="password", max_chars=256)
                invite = os.getenv("PHYSIOSENSE_INVITE_CODE")
                access = st.text_input("Invite code", type="password") if invite and action == "Create account" else ""
                submitted = st.form_submit_button(action, type="primary", width="stretch")
            if submitted:
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                    st.error("Enter a valid email address.")
                elif action == "Sign in":
                    saved = storage.login(email, password)
                    if saved:
                        enter(saved, email)
                    st.error("Email or password is incorrect.")
                elif len(password) < 8:
                    st.error("Choose a password with at least eight characters.")
                elif action == "Reset password":
                    new_code = storage.reset_password(email, recovery, password)
                    if new_code:
                        S.recovery_code = new_code
                        st.success("Password reset. You can sign in with your new password.")
                    else:
                        st.error("Email or recovery code is incorrect.")
                elif not name.strip():
                    st.error("Enter your name.")
                elif invite and access != invite:
                    st.error("The invite code does not match.")
                else:
                    try:
                        S.recovery_code = storage.signup(email, name.strip(), password)
                        enter(name.strip(), email)
                    except sqlite3.IntegrityError:
                        st.error("An account already exists for that address.")
            if action == "Reset password" and S.get("recovery_code"):
                st.caption("Save this new recovery code. The previous code has been retired.")
                st.code(S.recovery_code)
            if st.button("Explore demo", width="stretch"):
                enter("Demo visitor", f"demo-{uuid4()}")


@st.dialog("Backend connection")
def connection_dialog():
    settings = S.connection
    with st.form("connection_form", border=False):
        protocol = st.selectbox("API", ["MDP", "Legacy"], index=int(settings["protocol"] == "Legacy"))
        url = st.text_input("Backend URL", settings["url"])
        token = st.text_input("Dashboard user token", settings["token"], type="password",
                              help="Leave blank to use the server credential for the configured MDP URL.")
        device = st.text_input("Device ID", settings["device_id"], help="Leave blank to find the configured device.")
        submitted = st.form_submit_button("Save connection", type="primary", width="stretch")
    if submitted:
        try:
            url = validate_url(url)
            if protocol == "MDP" and not connection_token(dict(protocol=protocol, url=url, token=token.strip())):
                raise ValueError("Enter the dashboard user token from the backend owner.")
            if protocol == "MDP" and device.strip():
                device = str(UUID(device.strip()))
        except ValueError as exc:
            st.error(str(exc))
        else:
            S.connection = dict(url=url, protocol=protocol, token=token.strip(), device_id=device.strip())
            S.live = None
            S.live_rows = []
            S.feed = ""
            st.rerun()


def sidebar():
    with st.sidebar:
        wordmark()
        with st.container(key="navigation"):
            st.radio("Workspace navigation", VIEWS, label_visibility="collapsed", key="page")
        st.divider()
        st.radio("Data source", MODES, horizontal=True, key="mode")
        if S.mode == "Demo":
            scenarios = ["Auto cycle", *SCENARIOS]
            st.selectbox("Demo scenario", scenarios, index=scenarios.index(S.scenario), key="scenario_choice",
                         on_change=lambda: S.update(scenario=S.scenario_choice))
        st.toggle("Show skin conductance", value=S.show_eda, key="eda_choice",
                  on_change=lambda: S.update(show_eda=S.eda_choice))
        if st.button("Backend connection", width="stretch"):
            connection_dialog()
        st.divider()
        html(f'<div class="profile"><span class="avatar">{escape(S.user["name"][0].upper())}</span>'
             f'<span>{escape(S.user["name"])}</span></div>')
        if st.button("Sign out", width="stretch"):
            S.clear()
            st.rerun()


def update_feed():
    if S.mode == "Demo":
        if S.monitoring:
            S.tick += 1
            scenario = S.scenario
            if scenario == "Auto cycle":
                scenario = SCENARIOS[((S.tick - 1) // 8) % len(SCENARIOS)]
            reading = demo_reading(now(), S.tick, scenario)
            S.demo_rows = (S.demo_rows + [reading])[-80:]
        return S.demo_rows[-1] if S.demo_rows else None, "Demo paused" if not S.monitoring else "Demo data"

    if not S.monitoring:
        return (S.live or {}).get("reading"), "Monitoring paused"
    token = connection_token(S.connection)
    if not token and S.connection["protocol"] == "MDP":
        return None, "Connection needed"
    try:
        previous = S.live
        with st.spinner("Checking the backend…", show_time=False):
            S.live = latest(dict(S.connection, token=token))
        S.live_error = ""
    except httpx.HTTPStatusError as exc:
        S.live_error = {
            401: "Check the dashboard user token in Backend connection.",
            403: "The server rejected this token’s role. Use the dashboard user token.",
            404: "Check the device ID and API type in Backend connection.",
        }.get(exc.response.status_code, f"The backend returned HTTP {exc.response.status_code}.")
        return None, "Connection error"
    except httpx.HTTPError:
        S.live_error = "The backend did not respond. Check its URL and whether the server is running."
        return None, "Disconnected"
    except (ValueError, KeyError, TypeError, AttributeError):
        S.live_error = "The response does not match the selected API. Check the API type and backend version."
        return None, "Connection error"

    feed = f"{S.connection['url']}|{S.connection['protocol']}|{S.live['device_id']}"
    if feed != S.feed:
        S.feed, S.live_rows = feed, []
    reading = S.live["reading"]
    if reading and (not previous or reading != previous.get("reading") or not S.live_rows):
        if S.live_rows and S.live_rows[-1]["time"] == reading["time"]:
            S.live_rows = S.live_rows[:-1]
        S.live_rows = (S.live_rows + [reading])[-80:]
        storage.record(S.user["owner"], feed, reading)
    connected = "Connected · synthetic" if S.live.get("source") == "synthetic" else "Connected"
    return reading, {"fresh": connected, "stale": "Stale reading",
                     "never_seen": "Waiting for readings"}.get(S.live["status"], "Connected")


def page_header(title, note, status=None):
    tag = ""
    if status:
        level = ("good" if status.startswith("Connected") else "demo" if status == "Demo data" else "muted"
                 if "paused" in status.lower() or "Waiting" in status else "warn")
        tag = f'<span class="status {level}" role="status"><i></i>{escape(status)}</span>'
    html(f'<div class="page-heading"><div><h1>{title}</h1><p>{note}</p></div>{tag}</div>')


def metric_strip(reading):
    blocks = []
    for key, (label, unit, _) in METRICS.items():
        disabled = key == "eda" and not S.show_eda
        value = "—" if disabled else format_metric(reading, key)
        extra = "Channel off" if disabled else ("No reading" if value == "—" else {
            "heart_rate": "Pulse", "temperature": "Wrist surface",
            "motion": "Acceleration variability", "eda": "Electrodermal activity",
        }[key])
        blocks.append(f'<div class="metric"><div class="metric-label">{label}</div>'
                      f'<div class="metric-number">{value}<span>{unit}</span></div>'
                      f'<div class="metric-detail">{extra}</div></div>')
    html('<div class="metric-strip">' + "".join(blocks) + "</div>")


def line_chart(rows, metric, key, height=244, history=False):
    values = [(parse_time(row["time"]), row.get(metric)) for row in rows]
    if not any(value is not None for _, value in values):
        html('<div class="chart-empty">No measurements for this channel yet.</div>')
        return
    timestamps, series = zip(*values)
    _, unit, _ = METRICS[metric]
    color = COLORS[metric]
    fig = go.Figure(go.Scatter(
        x=timestamps, y=series, mode="lines" if len(series) > 1 else "markers",
        line={"color": color, "width": 2.5}, fill="tozeroy" if metric == "motion" else None,
        fillcolor="rgba(165,155,190,0.20)", connectgaps=False,
        hovertemplate="%{y:.2f} " + unit + "<extra></extra>",
    ))
    fig.update_layout(
        height=height, margin={"l": 4, "r": 10, "t": 8, "b": 2}, paper_bgcolor=PLOT_SURFACE,
        plot_bgcolor=PLOT_SURFACE, font={"family": "Arial, sans-serif", "size": 11, "color": PLOT_TEXT},
        hoverlabel={"bgcolor": "#25242a", "font_color": PLOT_SURFACE}, hovermode="closest",
        xaxis={"showgrid": False, "tickformat": "%b %d" if history else "%H:%M:%S", "nticks": 6,
               "linecolor": PLOT_GRID, "showline": True, "automargin": True},
        yaxis={"gridcolor": PLOT_GRID, "zeroline": False, "nticks": 5, "automargin": True,
               "ticksuffix": f" {unit}"},
    )
    st.plotly_chart(fig, width="stretch", theme=None, key=key, config={"displayModeBar": False, "scrollZoom": False})


def empty(message, detail):
    html(f'<div class="empty"><strong>{escape(message)}</strong><p>{escape(detail)}</p></div>')


def connection_state(status):
    descriptions = {
        "Connection needed": "Use Backend connection to enter the server URL and dashboard user token.",
        "Waiting for readings": "The backend is reachable. This device hasn’t uploaded a batch yet.",
        "Stale reading": "The last capture is over 30 seconds old. Check that the device is still uploading.",
    }
    if status in descriptions or status in ("Disconnected", "Connection error"):
        message = descriptions.get(status, S.get("live_error", ""))
        html(f'<div class="notice" role="status"><strong>{escape(status)}.</strong> {escape(message)}</div>')


def state_panel(reading):
    state = (reading or {}).get("state", "Awaiting readings")
    tone = "warn" if state == "Elevated stress" else "good" if state in ("Resting", "No stress detected") else "muted"
    reason = (reading or {}).get("reason", "A result will appear when a monitoring window is available.")
    score = (reading or {}).get("score")
    prediction_time = (reading or {}).get("prediction_time")
    with st.container(key="state-panel"):
        html(f'<span class="section-label">Estimated state</span><h2 class="state-title {tone}">{escape(state)}</h2>'
             f'<p class="state-copy">{escape(reason)}</p>')
        if score is not None:
            html(f'<div class="score-row"><span>Model stress score</span><strong>{score:.0%}</strong></div>')
        elif S.mode == "Demo":
            html('<div class="score-row"><span>Source</span><strong>Demo scenario</strong></div>')
        html(f'<div class="score-row"><span>Window end</span><strong>{clock(prediction_time)}</strong></div>')
        if st.button("Review or add feedback", key="quick_feedback", width="stretch"):
            S.open_feedback = True
            st.rerun()


def channel_panel(reading):
    with st.container(key="channel-panel"):
        html('<span class="section-label">Signal quality</span>')
        rows = []
        for key, (label, _, _) in METRICS.items():
            quality = (reading or {}).get("quality", {})
            status = quality.get({"heart_rate": "heart_rate", "temperature": "temp", "motion": "acc", "eda": "eda"}[key])
            if key == "eda" and not S.show_eda:
                display, style = "Off", "muted"
            elif (reading or {}).get(key) is not None:
                display, style = "Available", "good"
            else:
                display, style = {"noisy": ("Noisy", "warn"), "invalid": ("Invalid", "warn")}.get(status, ("Unavailable", "muted"))
            rows.append(f'<div class="signal-row"><span>{label}</span><span class="status {style}"><i></i>{display}</span></div>')
        html("".join(rows))


def overview(reading, status, rows):
    page_header("Overview", "Latest readings and physiological state.", status)
    connection_state(status)
    metric_strip(reading)
    main, rail = st.columns([1.75, 1], gap="medium")
    with main, st.container(key="main-chart"):
        html('<div class="chart-heading"><div><h2>Heart rate</h2><p>Recent measurements</p></div>'
             '<span class="chart-unit">BPM</span></div>')
        line_chart(rows, "heart_rate", "overview_hr", 296)
        label = "Simulated wearable" if S.mode == "Demo" else (S.live or {}).get("device", "Wearable")
        html(f'<div class="chart-footer"><span>{escape(label)}</span>'
             f'<span>Last capture <strong>{clock((reading or {}).get("time"))}</strong></span></div>')
    with rail:
        state_panel(reading)
        channel_panel(reading)


def sensor_stream(reading, status, rows):
    page_header("Sensor stream", "Monitor changes across each sensor channel.", status)
    connection_state(status)
    metric_strip(reading)
    left, right = st.columns(2, gap="medium")
    for index, (key, (label, unit, _)) in enumerate(METRICS.items()):
        if key == "eda" and not S.show_eda:
            continue
        with (left if index % 2 == 0 else right), st.container(key=f"stream-{key}"):
            html(f'<div class="chart-heading"><h2>{label}</h2><span class="chart-unit">{unit}</span></div>')
            line_chart(rows, key, f"stream_chart_{key}", 198)


def baseline_page(reading):
    page_header("Baseline", "Compare the latest measurements with a resting reference.")
    source = "Demo reference" if S.mode == "Demo" else "Live reference"
    baseline = S.baselines.get(S.mode, REFERENCE if S.mode == "Demo" else {})
    column, detail = st.columns([1.45, 1], gap="medium")
    with column, st.container(key="baseline-chart"):
        html(f'<div class="chart-heading"><div><h2>Compared with baseline</h2><p>{source} · 100% is the reference</p></div></div>')
        pairs = [(name, reading[key] / baseline[key] * 100) for key, (name, _, _) in METRICS.items()
                 if (reading or {}).get(key) is not None and baseline.get(key)]
        if pairs:
            fig = go.Figure(go.Bar(y=[item[0] for item in pairs], x=[item[1] for item in pairs],
                                   orientation="h", marker_color="#66557e",
                                   hovertemplate="%{x:.1f}%<extra></extra>"))
            fig.add_vline(x=100, line_dash="dot", line_color="#514761")
            fig.update_layout(height=230, paper_bgcolor=PLOT_SURFACE, plot_bgcolor=PLOT_SURFACE,
                              margin={"l": 5, "r": 12, "t": 10, "b": 5},
                              xaxis={"ticksuffix": "%", "gridcolor": PLOT_GRID, "automargin": True},
                              yaxis={"autorange": "reversed", "automargin": True},
                              font={"color": PLOT_TEXT, "size": 11})
            st.plotly_chart(fig, theme=None, width="stretch", key="baseline_plot", config={"displayModeBar": False})
        else:
            empty("No comparison yet", "Capture a reference after a valid reading comes in.")
    with detail, st.container(key="baseline-details"):
        html('<div class="chart-heading"><h2>Resting reference</h2></div>')
        for key, (name, unit, _) in METRICS.items():
            value = format_metric(baseline, key)
            html(f'<div class="signal-row"><span>{name}</span><strong>{value} {unit}</strong></div>')
        if st.button("Set reference from current reading", disabled=not reading, width="stretch"):
            S.baselines[S.mode] = {key: reading.get(key) for key in METRICS}
            st.rerun()
        st.caption("This reference is for dashboard comparison. ML calibration uses a separate resting capture.")


def history_page():
    page_header("History", "Review measurements and export a report.")
    period = st.segmented_control("Date range", ["Today", "7 days", "30 days"], default="Today", key="history_period")
    days = {"Today": 1, "7 days": 7, "30 days": 30}[period or "Today"]
    earliest = now().replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now() - timedelta(days=days)
    rows = demo_history(days, S.show_eda) if S.mode == "Demo" else (
        storage.history(S.user["owner"], S.feed, iso(earliest)) if S.feed else []
    )
    st.caption("Simulated readings" if S.mode == "Demo" else "Readings observed and saved by this dashboard.")
    if not rows:
        empty("No readings in this period", "Switch to the live overview to collect observations, then return here.")
        return
    primary, secondary = st.columns(2, gap="medium")
    for column, key in ((primary, "heart_rate"), (secondary, "temperature")):
        with column, st.container(key=f"history-{key}"):
            html(f'<div class="chart-heading"><h2>{METRICS[key][0]}</h2></div>')
            line_chart(rows, key, f"trend_{key}", 226, history=days > 1)
    report = [{"Captured (UTC)": clock(item["time"], "%Y-%m-%d %H:%M:%S"),
               "Heart rate (bpm)": item.get("heart_rate"), "Skin temperature (°C)": item.get("temperature"),
               "Movement (g)": item.get("motion"), "Conductance (µS)": item.get("eda") if S.show_eda else None,
               "State": item.get("state")} for item in reversed(rows)]
    with st.container(key="history-table"):
        count_label = "1 record" if len(report) == 1 else f"{len(report)} records"
        html(f'<div class="chart-heading"><h2>Readings</h2><span>{count_label}</span></div>')
        st.dataframe(report, hide_index=True, width="stretch")
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=list(report[0]))
        writer.writeheader()
        writer.writerows(report)
        heading = "".join(f"<th scope='col'>{escape(column)}</th>" for column in report[0])
        body = "".join("<tr>" + "".join(
            f"<td>{escape(str(value)) if value is not None else '—'}</td>" for value in item.values()
        ) + "</tr>" for item in report)
        report_html = (
            '<!doctype html><html lang="en"><meta charset="utf-8"><title>PhysioSense readings</title>'
            '<style>body{max-width:1000px;margin:2rem auto;padding:0 1rem;color:#25242a;font:14px system-ui}'
            'table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #d5cfe1;'
            'text-align:left;padding:8px}tr{break-inside:avoid}</style>'
            f'<h1>PhysioSense readings</h1><p>{escape(S.mode)} · {escape(period or "Today")}</p>'
            f'<table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></html>'
        )
        actions = st.columns(2, gap="small")
        with actions[0]:
            st.download_button("Download CSV", output.getvalue(), "physiosense-readings.csv", "text/csv")
        with actions[1]:
            st.download_button("Download printable report", report_html, "physiosense-report.html", "text/html",
                               help="Open the report and use your browser’s Print command.")


def feedback_page(reading):
    page_header("Feedback", "Record how you felt alongside the current prediction.")
    owner = S.user["owner"]
    legacy = S.mode == "Live" and S.connection["protocol"] == "Legacy"
    left, right = st.columns([1.25, 1], gap="medium")
    with left, st.container(key="feedback-form"):
        st.markdown("### Current prediction")
        st.text((reading or {}).get("state", "No prediction available"))
        with st.form("feedback", clear_on_submit=True, border=False):
            selected = st.radio("How did it feel?", FEEDBACK, index=None)
            comment = st.text_area("Additional notes", max_chars=500)
            submitted = st.form_submit_button("Save feedback", type="primary")
        if submitted:
            if not selected and not comment.strip():
                st.error("Choose a response or add a note.")
            else:
                entry = {
                    "timestamp": iso(now()), "predictedState": (reading or {}).get("state", "Unavailable"),
                    "selectedOption": selected, "customComment": comment.strip(),
                    "userFeedback": " · ".join(part for part in (selected, comment.strip()) if part),
                    "vitals": {field: (reading or {}).get(key) for field, key in
                               zip(("hr", "temp", "mov", "gsr"), METRICS)},
                    "source": S.mode, "feed": S.feed, "syncedToApi": False,
                }
                if legacy:
                    entry["legacy_url"] = S.connection["url"]
                    entry["syncedToApi"] = post_legacy_feedback(S.connection, entry)
                storage.save_feedback(owner, entry)
                st.success("Feedback saved.")
    with right, st.container(key="feedback-log"):
        st.markdown("### Feedback log")
        entries = storage.feedback_log(owner)
        if not entries:
            empty("No feedback yet", "Your notes will appear here after you save them.")
        for item in entries:
            st.caption(f'{clock(item["timestamp"], "%b %d, %H:%M UTC")} · {item["source"]} · '
                       f'{"Synced" if item["syncedToApi"] else "Saved locally"}')
            st.text(item["userFeedback"])
            if legacy and item.get("legacy_url") == S.connection["url"] and not item["syncedToApi"]:
                if st.button("Retry sync", key=f'retry-{item["id"]}'):
                    if post_legacy_feedback(S.connection, item):
                        storage.mark_synced(owner, item)
                        st.rerun()
                    st.error("The legacy feedback endpoint could not save this entry.")
        if entries and st.checkbox("Confirm clearing this feedback log"):
            if st.button("Clear log"):
                storage.clear_feedback(owner)
                st.rerun()


if not S.get("user"):
    auth_screen()
    st.stop()

S.setdefault("mode", "Demo")
S.setdefault("connection", DEFAULT_SETTINGS.copy())
S.setdefault("monitoring", True)
S.setdefault("scenario", "Auto cycle")
S.setdefault("show_eda", True)
S.setdefault("tick", 0)
S.setdefault("live", None)
S.setdefault("feed", "")
S.setdefault("live_rows", [])
S.setdefault("baselines", {})
if "demo_rows" not in S:
    beginning = now()
    S.demo_rows = [demo_reading(beginning - timedelta(seconds=(34 - i) * 2), i) for i in range(34)]

if S.pop("open_feedback", False):
    S.page = "Feedback"
sidebar()
if S.get("recovery_code"):
    with st.container(key="recovery"):
        st.info("Save this recovery code somewhere safe. You’ll need it if you forget your password.")
        st.code(S.recovery_code)
        if st.button("I saved the code"):
            del S.recovery_code
            st.rerun()

if S.page in ("Overview", "Sensor stream"):
    with st.container(key="monitoring-toolbar"):
        if st.button("Pause monitoring" if S.monitoring else "Resume monitoring"):
            S.monitoring = not S.monitoring
            st.rerun()


@st.fragment(run_every=(2 if S.mode == "Demo" else 10) if S.monitoring else None)
def monitor():
    reading, status = update_feed()
    rows = S.demo_rows if S.mode == "Demo" else S.live_rows
    if S.page == "Overview":
        overview(reading, status, rows)
    elif S.page == "Sensor stream":
        sensor_stream(reading, status, rows)
    elif S.page == "Baseline":
        baseline_page(reading)
    elif S.page == "History":
        history_page()
    else:
        feedback_page(reading)


if S.page in ("Overview", "Sensor stream", "Baseline"):
    monitor()
elif S.page == "History":
    history_page()
else:
    reading = S.demo_rows[-1] if S.mode == "Demo" else (S.live or {}).get("reading")
    feedback_page(reading)
