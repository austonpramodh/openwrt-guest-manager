import streamlit as st
import paramiko
import yaml
import time
import re
import json
from dataclasses import dataclass, asdict
from typing import List, Optional, Tuple, Dict
from streamlit_server_state import server_state, server_state_lock
import warnings
from cryptography.utils import CryptographyDeprecationWarning
from wonderwords import RandomWord
import random
import qrcode
from io import BytesIO

# Suppress the specific TripleDES warning from the cryptography library
warnings.filterwarnings("ignore", category=CryptographyDeprecationWarning)

# -----------------------------
# Settings
# -----------------------------
DEBUG = True

def debug(msg: str):
    if DEBUG:
        print(f"[DEBUG] {msg}")


# -----------------------------
# Data models
# -----------------------------
@dataclass
class Device:
    name: str; host: str; user: str = "root"; port: int = 22; password: Optional[str] = None
    key_path: Optional[str] = None; guest_sections: Optional[List[str]] = None; reload_cmd: str = "wifi reload"

@dataclass
class WifiClient:
    mac_address: str; hostname: Optional[str]; signal: str; snr: str; rx_rate: str; tx_rate: str


# -----------------------------
# SSH helpers
# -----------------------------
@st.cache_resource(show_spinner=False)
def _connect_ssh_globally(name: str, host: str, port: int, user: str, password: Optional[str], key_path: Optional[str]) -> paramiko.SSHClient:
    debug(f"Creating new GLOBAL SSH connection for {name}")
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    pkey = paramiko.RSAKey.from_private_key_file(key_path) if key_path else None
    c.connect(
        hostname=host, port=port, username=user, password=password, pkey=pkey,
        timeout=10, banner_timeout=10, auth_timeout=10, look_for_keys=False, allow_agent=False,
    )
    return c

def get_ssh_client(device: Device) -> paramiko.SSHClient:
    return _connect_ssh_globally(
        device.name, device.host, device.port, device.user, device.password, device.key_path
    )

def run_cmd(device: Device, cmd: str) -> Tuple[str, str, int]:
    try:
        client = get_ssh_client(device)
        transport = client.get_transport()
        if not transport or not transport.is_active():
            debug(f"Cached connection for {device.name} is inactive. Clearing cache to reconnect.")
            _connect_ssh_globally.clear()  # type: ignore
            client = get_ssh_client(device)
        _, stdout, stderr = client.exec_command(cmd, timeout=30)
        out = stdout.read().decode("utf-8", "ignore").strip()
        err = stderr.read().decode("utf-8", "ignore").strip()
        code = stdout.channel.recv_exit_status()
        debug(f"[{device.name}] Command='{cmd}', Exit={code}, Out='{out}', Err='{err}'")
        return out, err, code
    except Exception as e:
        debug(f"SSH command failed for {device.name}: {e}. Invalidating global cache.")
        _connect_ssh_globally.clear()  # type: ignore
        return "", str(e), -1

def close_all_connections():
    debug("Clearing all cached SSH connections.")
    _connect_ssh_globally.clear()  # type: ignore

# -----------------------------
# OpenWrt guest helpers
# -----------------------------
def set_guest_enabled(device: Device, sections: List[str], enable: bool) -> Tuple[bool, str]:
    if not sections: return False, "No guest sections to update"
    val = "0" if enable else "1"
    cmds = [f"uci set wireless.{s}.disabled={val}" for s in sections] + ["uci commit wireless", device.reload_cmd]
    out, err, code = run_cmd(device, f"sh -c '{' && '.join(cmds)}'")
    return (True, "OK") if code == 0 else (False, err or out or "Unknown error")

def set_guest_password(device: Device, sections: List[str], new_password: str) -> Tuple[bool, str]:
    if not sections: return False, "No guest sections to update"
    cmds = [f"uci set wireless.{s}.key='{new_password}'" for s in sections] + ["uci commit wireless", device.reload_cmd]
    out, err, code = run_cmd(device, f"sh -c '{' && '.join(cmds)}'")
    return (True, "OK") if code == 0 else (False, err or out or "Unknown error")

def generate_random_password() -> str:
    r = RandomWord()
    words = r.random_words(2, include_parts_of_speech=["adjectives", "nouns"], word_min_length=4, word_max_length=8)
    if not words or len(words) < 2: words = ["Happy", "Panda"] # Fallback
    adjective, noun = words
    random_number = random.randint(10, 99)
    return f"{adjective.capitalize()}-{noun.capitalize()}-{random_number}"

def generate_wifi_qr_code(ssid: str, password: str, encryption: str) -> BytesIO:
    auth_type = "WPA"
    if "wep" in encryption: auth_type = "WEP"
    elif "none" in encryption: auth_type = "nopass"
    wifi_string = f"WIFI:T:{auth_type};S:{ssid};P:{password};;"
    # qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=4)
    qr = qrcode.QRCode(version=1, error_correction=qrcode.ERROR_CORRECT_L, box_size=10, border=4)
    qr.add_data(wifi_string)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf

def device_guest_status(device: Device) -> dict:
    try:
        out_uci, err_uci, code_uci = run_cmd(device, "uci show wireless")
        if code_uci != 0: raise RuntimeError(f"Failed to get wireless config on {device.name}: {err_uci or out_uci}")
        config = {}
        for line in out_uci.splitlines():
            try:
                left, value = line.strip().split("=", 1)
                parts = left.split("."); section, option = parts[1], parts[2]
                if section not in config: config[section] = {}
                config[section][option] = value.strip("'\"")
            except (ValueError, IndexError): continue
        out_ubus, _, code_ubus = run_cmd(device, "ubus call network.wireless status")
        live_map = {i["section"]: i for r in json.loads(out_ubus).values() for i in r.get("interfaces", [])} if code_ubus == 0 else {}
        guest_names = device.guest_sections or [s for s, o in config.items() if "ssid" in o and "guest" in o.get("ssid", "").lower()]
        guest_sections, any_enabled = [], False
        for name in guest_names:
            opts, is_live = config.get(name, {}), name in live_map
            is_disabled = not is_live
            guest_sections.append({
                "name": name,
                "ssid": opts.get("ssid", "(no-ssid)"),
                "password": opts.get("key", "N/A"),
                "encryption": opts.get("encryption", "none"),
                "disabled": is_disabled,
                "ifname": live_map[name].get("ifname") if is_live else None
            })
            if not is_disabled: any_enabled = True
        return {"ok": True, "error": "", "sections": guest_sections, "overall_enabled": any_enabled}
    except Exception as e:
        debug(f"Error parsing status for {device.name}: {e}")
        return {"ok": False, "error": str(e), "sections": [], "overall_enabled": False}

def get_dhcp_leases(device: Device, dhcp_server: Optional[Device] = None) -> Dict[str, str]:
    target = dhcp_server or device
    out, _, code = run_cmd(target, "cat /tmp/dhcp.leases")
    return {p[1].upper(): p[3] for l in out.splitlines() for p in [l.strip().split()] if len(p) >= 4 and p[3] != "*"} if code == 0 else {}

def get_guest_clients(device: Device, guest_sections: List[Dict], dhcp_server: Optional[Device]) -> List[WifiClient]:
    clients, lease_map = [], get_dhcp_leases(device, dhcp_server=dhcp_server)
    for ifname in [s["ifname"] for s in guest_sections if not s["disabled"] and s.get("ifname")]:
        out, _, code = run_cmd(device, f"iwinfo {ifname} assoclist")
        if code == 0 and out:
            for block in out.strip().split("\n\n"):
                main_re = re.search(r"^([0-9A-F:]{17})\s+(-?\d+\s?dBm).*\(SNR\s+(\d+)\)", block)
                if main_re:
                    mac = main_re.group(1).upper()
                    rx_re, tx_re = re.search(r"RX:\s+(.*?)\s+\d+\s+Pkts", block), re.search(r"TX:\s+(.*?)\s+\d+\s+Pkts", block)
                    clients.append(WifiClient(mac, lease_map.get(mac, "N/A"), main_re.group(2), f"{main_re.group(3)} dB", rx_re.group(1).strip() if rx_re else "N/A", tx_re.group(1).strip() if tx_re else "N/A"))
    return clients

def get_first_active_guest_network(statuses: dict) -> Optional[dict]:
    """Finds the first enabled guest network and returns its details."""
    for device_status in statuses.values():
        if device_status.get("ok"):
            for section in device_status.get("sections", []):
                if not section.get("disabled") and section.get("password") != 'N/A':
                    return section
    return None

# -----------------------------
# State Management & Config
# -----------------------------
def initialize_state(devices: List[Device]):
    with server_state_lock["statuses"], server_state_lock["update_job"], server_state_lock["password_job"]:
        if "statuses" not in server_state: server_state.statuses = {}
        if "update_job" not in server_state: server_state.update_job = None
        if "password_job" not in server_state: server_state.password_job = None
        devices_to_fetch = [dev for dev in devices if dev.name not in server_state.statuses]
        if not devices_to_fetch: return
        new_statuses = {dev.name: device_guest_status(dev) for dev in devices_to_fetch}
        current_statuses = server_state.statuses.copy(); current_statuses.update(new_statuses); server_state.statuses = current_statuses

def set_update_job(device_name: str, enable: bool):
    with server_state_lock["update_job"]: server_state.update_job = (device_name, enable)

def set_password_job(state: Optional[str], new_pass: Optional[str] = None):
    with server_state_lock["password_job"]:
        if state is None: server_state.password_job = None
        else: server_state.password_job = (state, new_pass)

@st.cache_resource(show_spinner=False)
def load_devices(config_path: str="devices.yaml") -> Tuple[List[Device], Optional[Device]]:
    try:
        with open(config_path, "r", encoding="utf-8") as f: cfg = yaml.safe_load(f) or {}
        devices_list = [Device(**item) for item in cfg.get("devices", [])]
        dhcp_server = Device(**cfg["dhcp_server"]) if "dhcp_server" in cfg and isinstance(cfg.get("dhcp_server"), dict) else None
        return devices_list, dhcp_server
    except FileNotFoundError: return [], None

# -----------------------------
# UI
# -----------------------------
st.set_page_config(page_title="OpenWrt Guest Manager", page_icon="🧭", layout="wide")
st.title("OpenWrt Guest Network Manager")

@st.dialog("Connect to Guest Wi-Fi")
def show_qr_dialog(section_info):
    """Displays the QR code pop-up."""
    st.subheader(f"SSID: `{section_info['ssid']}`")
    st.write(f"Password: `{section_info['password']}`")
    qr_image = generate_wifi_qr_code(section_info['ssid'], section_info['password'], section_info['encryption'])
    st.image(qr_image, use_container_width=True)
    if st.button("Close", use_container_width=True):
        st.rerun()

devices, dhcp_server = load_devices()

with st.sidebar:
    st.header("Configuration"); st.markdown("Edit `devices.yaml` and refresh.")
    if st.button("Refresh Config & Devices"):
        close_all_connections()
        load_devices.clear(); # type: ignore
        with server_state_lock["statuses"], server_state_lock["update_job"], server_state_lock["password_job"]:
            server_state.statuses, server_state.update_job, server_state.password_job = {}, None, None
        st.rerun()

if not devices: st.warning("`devices.yaml` not found or contains no devices.")
needs_initialization = any(dev.name not in server_state.get("statuses", {}) for dev in devices)
if needs_initialization:
    with st.spinner("Performing initial check on all devices..."):
        initialize_state(devices)
else:
    initialize_state(devices)

with server_state_lock["update_job"]: current_job = server_state.update_job
with server_state_lock["password_job"]: password_job = server_state.password_job
with server_state_lock["statuses"]: all_statuses = server_state.statuses
is_any_job_running = current_job is not None or (password_job is not None and password_job[0] == 'run')

# --- Main UI ---
if devices:
    st.header("Global Controls")
    c1, c2, c3 = st.columns(3)
    c1.button("Enable All", on_click=set_update_job, args=("ALL", True), use_container_width=True, type="primary", disabled=is_any_job_running)
    c2.button("Disable All", on_click=set_update_job, args=("ALL", False), use_container_width=True, type="secondary", disabled=is_any_job_running)
    
    # Find a network to use for the QR code
    active_network_info = get_first_active_guest_network(all_statuses)
    c3.button("Show Wi-Fi QR Code", on_click=show_qr_dialog, args=(active_network_info,), use_container_width=True, disabled=is_any_job_running or not active_network_info)

    st.subheader("Global Password Control")
    if password_job is None:
        st.button("Generate New Global Password", on_click=set_password_job, args=('generate', None), use_container_width=True, disabled=is_any_job_running)
    elif password_job[0] == 'generate':
        new_pass = generate_random_password()
        st.info(f"Generated new password: **{new_pass}**")
        c1, c2 = st.columns(2)
        c1.button("Confirm & Apply to All", on_click=set_password_job, args=('run', new_pass), use_container_width=True)
        c2.button("Cancel", on_click=set_password_job, args=(None, None), use_container_width=True)
    st.divider()

is_bulk_enable_job = current_job and current_job[0] == "ALL"
is_bulk_password_job = password_job and password_job[0] == 'run'

if is_bulk_enable_job or is_bulk_password_job:
    successes, failures = [], []
    task_name = "Bulk Update"
    pb = None

    if is_bulk_enable_job:
        action_str = "Enabling" if current_job[1] else "Disabling"
        st.info(f"Bulk update in progress: {action_str} all guest networks...")
        pb = st.progress(0, text="Starting...")
        for i, dev in enumerate(devices):
            pb.progress((i)/len(devices), text=f"Processing {dev.name}...")
            status = all_statuses.get(dev.name, {})
            sections = [s["name"] for s in status.get("sections", []) if s.get("name")]
            if sections:
                ok, err = set_guest_enabled(dev, sections, enable=current_job[1])
                if ok: successes.append(dev.name)
                else: failures.append(f"{dev.name}: {err}")
            else:
                failures.append(f"{dev.name}: No guest sections found.")
            time.sleep(1)

    elif is_bulk_password_job:
        new_pass = password_job[1]
        st.info(f"Applying new global password to all devices...")
        pb = st.progress(0, text="Starting...")
        for i, dev in enumerate(devices):
            pb.progress((i)/len(devices), text=f"Processing {dev.name}...")
            status = all_statuses.get(dev.name, {})
            sections = [s["name"] for s in status.get("sections", []) if s.get("name")]
            if sections:
                ok, err = set_guest_password(dev, sections, new_pass)
                if ok: successes.append(dev.name)
                else: failures.append(f"{dev.name}: {err}")
            else:
                failures.append(f"{dev.name}: No guest sections found.")
            time.sleep(1)
    if pb:
        pb.empty()
    st.subheader(f"{task_name} Report")
    if successes:
        st.success("Succeeded:")
        st.markdown("\n".join(f"- {name}" for name in successes))
    if failures:
        st.error("Failed:")
        st.markdown("\n".join(f"- {err}" for err in failures))

    st.info("Refreshing all device statuses...")
    with server_state_lock["statuses"]: s = {}; [s.update({d.name: device_guest_status(d)}) for d in devices]; server_state.statuses = s
    with server_state_lock["update_job"]: server_state.update_job = None
    with server_state_lock["password_job"]: server_state.password_job = None
    if st.button("Acknowledge"):
        st.rerun()

elif not needs_initialization:
    for dev in devices:
        is_this_device_updating = current_job and current_job[0] == dev.name
        status = all_statuses.get(dev.name)
        with st.container(border=True):
            if not status or not status["ok"]:
                st.error(f"**{dev.name}** ({dev.host}) - {status['error'] if status else 'Could not retrieve status.'}")
                continue

            info, action = st.columns([3, 1])
            with info:
                st.subheader(dev.name); st.caption(dev.host)
                if not status.get("sections"):
                    st.warning("No guest networks found.")
                for s in status.get("sections", []):
                    state_icon = '🟢' if not s['disabled'] else '🔴'
                    net_info = f"`{s['name']}` — **{s['ssid']}** {state_icon} — 🔑 `{s.get('password', 'N/A')}`"
                    st.markdown(f"- {net_info}")

            with action:
                if is_this_device_updating:
                    st.info("UPDATING...")
                    ok, err = set_guest_enabled(dev, [s["name"] for s in status["sections"]], enable=current_job[1])
                    time.sleep(3)
                    if ok: st.toast(f"Guest Wi-Fi updated on {dev.name}", icon="✅")
                    else: st.error(f"Failed: {err}")
                    with server_state_lock["statuses"]: s = server_state.statuses; s[dev.name] = device_guest_status(dev); server_state.statuses = s
                    with server_state_lock["update_job"]: server_state.update_job = None
                    st.rerun()
                else:
                    enabled = status.get("overall_enabled", False)
                    btn_disabled = is_any_job_running
                    if enabled:
                        st.success("ENABLED")
                        st.button("Disable", key=f"disable-{dev.name}", on_click=set_update_job, args=(dev.name, False), use_container_width=True, disabled=btn_disabled)
                    else:
                        st.warning("DISABLED")
                        st.button("Enable", key=f"enable-{dev.name}", on_click=set_update_job, args=(dev.name, True), use_container_width=True, disabled=btn_disabled or not status.get("sections"))
            
            if status.get("overall_enabled"):
                with st.expander("**Connected Guest Clients**"):
                    with st.spinner(f"Checking for clients on {dev.name}..."):
                        clients = get_guest_clients(dev, status.get("sections", []), dhcp_server)
                    if clients:
                        st.dataframe([asdict(c) for c in clients], use_container_width=True, column_order=("hostname", "mac_address", "signal", "snr", "rx_rate", "tx_rate"), hide_index=True)
                    else:
                        st.caption("No clients are currently connected.")

st.divider()
with st.expander("Example devices.yaml"):
    st.code("""# A list of your OpenWrt Wi-Fi access points
devices:
  - name: Living Room AP
    host: 192.168.1.2
    user: root
    key_path: /path/to/your/private/ssh/key
  - name: Garage AP
    host: 192.168.1.3
    user: root
    password: yourpassword

# Optional: Define a central DHCP server.
dhcp_server:
  name: Main Router
  host: 192.168.1.1
  user: root
  key_path: /path/to/your/private/ssh/key
""", language="yaml")