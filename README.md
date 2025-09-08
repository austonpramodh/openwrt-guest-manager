# OpenWrt Guest Network Manager

This project provides a **Streamlit-based web interface** to manage **OpenWrt Guest Wi-Fi networks** across one or more access points (APs).  
It allows you to:

- Enable or disable guest Wi-Fi on all APs at once, or individually.
- Generate and apply a **new global Wi-Fi password** across all devices.
- View and manage connected guest clients.
- Display a **Wi-Fi QR code** for easy guest access.
- Manage everything securely over SSH using `paramiko`.

---

## 🚀 Features

- **Multi-device support** — manage multiple OpenWrt access points from a single dashboard.
- **Global controls** — bulk enable/disable Wi-Fi or set a shared guest password.
- **Connected clients view** — see real-time connected guest clients with signal strength, SNR, RX/TX rates.
- **QR code pop-up** — generate a scannable QR code for your guest network.
- **Automatic SSH caching** — persistent SSH connections with reconnection handling.
- **Streamlit UI** — simple, interactive, and mobile-friendly.

---

## 📸 Screenshots

![IMAGE 1](./img/img1.png)
![IMAGE 1](./img/img2.png)

---

## 📦 Installation

### Prerequisites
- Python 3.9+  
- OpenWrt devices accessible over SSH  
- `devices.yaml` configuration file (see below)  

### Install locally
```bash
git clone https://github.com/austonpramodh/openwrt-guest-manager.git
cd openwrt-guest-manager
pip install -r requirements.txt
streamlit run app.py
```

### Run with Docker

The project includes a `docker-compose.yml` for easy deployment:

```yaml
services:
  openwrt-guest:
    build: .
    image: docker-registry.apps.intra.auston.xyz/streamlit-openwrt-guest:latest
    ports:
      - "8501:8501"
    volumes:
      - ./devices.yaml:/app/devices.yaml:ro
```

Start the service:

```sh
docker compose up -d
```

Access the UI at: http://localhost:8501

---

### ⚙️ Configuration

Create a devices.yaml in the project root:

```yaml
# A list of your OpenWrt Wi-Fi access points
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

```

* `devices`: List of OpenWrt APs you want to manage.

* `dhcp_server`: Optional — if your APs are bridged, you can specify a central DHCP server to resolve hostnames.

---

### 🖥️ Usage

1. Start the app (locally or via Docker).
1. Open the UI in your browser.
1. Use the sidebar to refresh devices from `devices.yaml`.
1. Use Global Controls to enable/disable all guest networks.
1. Generate a new password and apply it to all devices.
1. Click "Show Wi-Fi QR Code" to display a scannable QR code.
1. Expand a device card to view connected clients.

---

### 📂 Project Structure

```sh
.
├── app.py              # Main Streamlit application
├── devices.yaml        # Example configuration file
├── requirements.txt    # Python dependencies
├── Dockerfile          # Docker build definition
├── docker-compose.yml  # Example deployment
└── README.md           # This documentation
```

---

## 🔧 Tech Stack

- [Streamlit](https://streamlit.io/) — interactive UI
- [Paramiko](https://www.paramiko.org/) — SSH connections to OpenWrt devices
- [PyYAML](https://pyyaml.org/) — device configuration parsing
- [qrcode](https://github.com/lincolnloop/python-qrcode) — Wi-Fi QR code generation
- [Wonderwords](https://github.com/matheusfelipeog/wonderwords) — random password generation
- [OpenWrt](https://openwrt.org/) — supported Wi-Fi firmware

---

## 🛡️ Security Notes

- SSH keys are recommended over passwords.  
- Ensure your `devices.yaml` is **mounted read-only** (`:ro`) when running in Docker.  
- Use `key_path` instead of plain-text passwords where possible.  

---

## 📜 License

MIT License — free to use, modify, and distribute.

---

## 🤝 Contributing

Pull requests and issues are welcome!  
Please open a GitHub issue for bugs or feature requests.

