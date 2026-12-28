# Setup Raspberry Pi 5 + ArduCam IMX519

Guía paso a paso completa: desde flashear la microSD hasta dejar Captua funcionando en una Raspberry Pi 5 con dos cámaras ArduCam IMX519.

## Requisitos previos

- Raspberry Pi 5 (8GB recomendado)
- 2x Arducam IMX519 (SKU: B0371)
- 2x cable ribbon CSI 22-a-22 pines (15-20 cm recomendado)
- Fuente oficial 5V/3A o superior (27W recomendado)
- microSD (16GB o más)

---

## 0. Flashear la microSD con Raspberry Pi Imager

**Importante:** con cámaras Pi, lo que Captua ofrece depende del sistema operativo.

- Con Debian 12 "Bookworm" (la opción `Raspberry Pi OS (Legacy, 64-bit) Lite` de Raspberry Pi Imager), Captua tiene previsualización, controles de enfoque y de zoom, y captura en RAW.
- Con Debian 13 "Trixie" (la opción `Raspberry Pi OS Lite (64-bit)`), Captua guarda solo imágenes JPEG y no tiene previsualización ni control de zoom. Las cámaras tampoco enfocan solas: antes de empezar a digitalizar, presiona "Calibrar el enfoque" para cada una. Captua guarda la posición del lente y lo pone en esa posición en cada captura. Si no calibras una cámara, Captua toma las fotos de esa cámara con el lente donde esté. Trixie incluye Python 3.13 y el backend usa Python 3.11 (instalado con `pixi`), así que el backend no puede cargar `picamera2` y maneja las cámaras con `rpicam-still`.

**Para tener todas las funciones, selecciona `Raspberry Pi OS (Legacy, 64-bit) Lite`.** Con cualquiera de los dos sistemas, usa la versión Lite, que no tiene entorno de escritorio: Captua no lo necesita.

**Pasos en Raspberry Pi Imager:**

1. Elige el dispositivo: **Raspberry Pi 5**.
2. Elige el sistema operativo: `Raspberry Pi OS (Legacy, 64-bit) Lite`. Búscalo en la lista completa, porque no es la primera opción que muestra Imager.
3. En **opciones avanzadas** (ícono de engranaje ⚙️):
   - **Usuario:** `pi` (obligatorio — los scripts de servicio e instalación de kiosko tienen hardcodeado `User=pi` y `/home/pi/captua`)
   - **Habilitar SSH** (si vas a hacer provisión headless)
4. Flashea la microSD.

---

## 1. Conexión física de las cámaras

Antes de encender la Pi:

- La Pi 5 tiene dos conectores CSI: **CAM0** y **CAM1**.
- Conecta una ArduCam en cada uno con el ribbon de 22 pines.
- **Orientación:** el refuerzo azul hacia afuera (hacia el puerto Ethernet), contactos metálicos hacia adentro (hacia la placa) — en ambos puertos.
- Verifica que el pestillo del conector quede completamente cerrado.
- Conecta heatsinks/cooling si aplica.
- Inserta la microSD, conecta la fuente oficial, enciende. Conecta periféricos o deja SSH habilitado para operación headless.

---

## 2. Software de cámaras (nivel sistema operativo)

> **Nota:** en Bookworm, los `rpicam-apps` oficiales de Raspberry Pi no detectaron el IMX519 de forma confiable en nuestras pruebas, así que usamos el paquete de Arducam. En Trixie no hace falta instalar ese paquete: los `rpicam-apps` del sistema detectan las dos cámaras cuando `config.txt` tiene las líneas que se indican más abajo. En Trixie, pasa directamente a editar `config.txt`.

```bash
wget -O install_pivariety_pkgs.sh https://github.com/ArduCAM/Arducam-Pivariety-V4L2-Driver/releases/download/install_script/install_pivariety_pkgs.sh
chmod +x install_pivariety_pkgs.sh

./install_pivariety_pkgs.sh -p libcamera_dev
./install_pivariety_pkgs.sh -p libcamera_apps
```

Edita el boot config:

```bash
sudo nano /boot/firmware/config.txt
```

Agrega al final del archivo:

```
# Disable auto-detect (doesn't catch third-party sensors reliably)
camera_auto_detect=0

[all]
dtoverlay=imx519,cam0
dtoverlay=imx519
```

> La primera línea (`imx519,cam0`) habilita explícitamente CAM0. La segunda (`imx519`) permite que el kernel detecte CAM1. Ambas son necesarias para dual-cámara.

Opcional — logging de debug:
```
dtdebug=1
```

Guarda y reinicia:

```bash
sudo reboot
```

---

## 3. Verificar detección de cámaras (nivel SO)

```bash
rpicam-hello --list-cameras
```

Salida esperada (dual IMX519):

```
Available cameras
-----------------
0 : imx519 [4656x3496 …] (/base/axi/pcie@…/i2c@88000/imx519@1a)
1 : imx519 [4656x3496 …] (/base/axi/pcie@…/i2c@80000/imx519@1a)
```

Confirmar el media graph (opcional):
```bash
v4l2-ctl --list-devices
media-ctl -p
```

### Prueba rápida

```bash
rpicam-hello --camera 0 -t 5000
rpicam-hello --camera 1 -t 5000

rpicam-jpeg --camera 0 -o cam0.jpg
rpicam-jpeg --camera 1 -o cam1.jpg
```

⚠️ **No continúes al paso 4 hasta confirmar que ambas cámaras aparecen en `--list-cameras`.**

### Troubleshooting

| Problema | Solución |
|---|---|
| `Error -5: failed to read chip id` | Sensor no responde por I²C — reasienta el ribbon, revisa orientación, prueba swap CAM0 ↔ CAM1 |
| Solo se detecta una cámara | Confirma que ambas líneas `dtoverlay` están en el config |
| No aparece `/dev/video0` | `dmesg \| grep imx` |
| Sospecha de undervoltage | `vcgencmd get_throttled` → `0x0` = saludable, distinto de cero = usar fuente oficial |
| Logs de debug (si `dtdebug=1`) | `dmesg \| grep -i imx` y `sudo vcdbg log msg` |
| `ModuleNotFoundError: No module named 'libcamera._libcamera'` al correr el backend | El sistema operativo no es Bookworm y la versión de Captua es anterior a la 0.4.0. Verifica con `cat /etc/os-release`. Si dice `trixie`, actualiza Captua a la 0.4.0 o posterior, o vuelve a flashear la microSD con la opción "Legacy" (ver paso 0) |

---

## 4. Prerrequisitos de software general

Ninguno de estos viene con Raspberry Pi OS Lite recién flasheado:

```bash
sudo apt update && sudo apt install -y git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

Instala la versión exacta de `pixi` que usa el proyecto — las versiones anteriores no pueden leer el formato actual del `pixi.lock` (ver `scripts/setup.sh`):

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_VERSION=v0.73.0 bash
```

Aplica ambos cambios (grupo `docker` + `PATH` de `pixi`) sin cerrar la terminal:

```bash
exec bash -l
```

O manualmente, si prefieres verificar cada uno por separado:
```bash
newgrp docker
source ~/.bashrc
```

---

## 5. Clonar el repositorio

```bash
git clone https://github.com/UCSB-AMPLab/captua.git ~/captua
cd ~/captua
```

El repositorio es público: no necesitas cuenta de GitHub ni llave SSH.

---

## 6. Provisión inicial (requiere internet)

```bash
sudo ./scripts/setup.sh
```

Este script crea el `.env` si no existe, construye las imágenes Docker, instala el entorno de `pixi`, y aplica las migraciones de base de datos.

---

## 7. Link de cámaras (específico del proyecto)

```bash
cd backend
pixi install --locked
pixi run setup-camera-link
```

---

## 8. Arrancar el sistema

**Contenedores** (Postgres + Nginx, overlay de producción para Pi):

```bash
cd ~/captua
docker compose -f docker-compose.yml -f docker-compose.pi.yml up -d --pull never
```

**Backend nativo** (obligatorio para acceso a cámaras — depende de `libcamera`/`picamera2`, específicas de Raspberry Pi), en otra terminal o sesión SSH:

```bash
cd ~/captua/backend
pixi run start
```

> Si estás en modo desarrollo/pruebas y quieres hot-reload en vez de modo producción estricto, usa `pixi run dev` en lugar de `pixi run start`.

---

## 9. Verificar que todo levantó

```bash
curl http://localhost:8000/health   # → {"status":"ok"}
curl -I http://localhost            # → HTTP 200
```

**Acceso:**
- `http://localhost` → Nginx, sirve el frontend y proxea `/api/` al backend
- `http://localhost:8000/docs` → API directa

---

## 10. Verificar detección de cámaras a nivel de aplicación

El endpoint `/cameras/devices` requiere autenticación (JWT) — un `curl` sin sesión iniciada devolverá `{"detail":"Not authenticated"}`, lo cual **no** significa que las cámaras fallen. Para probarlo de verdad:

1. Desde otro computador en la misma red que la Pi, abre `http://captua.local` en el navegador. Si no abre, escribe la IP de la Pi en lugar de `captua.local`.
2. Crea de inmediato la cuenta del administrador: mientras no exista, cualquier persona conectada a la misma red puede crearla. Deja vacío el campo **Token de arranque**, aunque la página diga que lo necesitas: en esta instalación no hay token.
3. Ve a la sección de cámaras/captura de la interfaz y confirma que detecta ambas ArduCam.

Si el backend no las detecta y el log muestra algo como:
```
Failed to list camera devices: picamera2 failed to import: ModuleNotFoundError("No module named 'libcamera._libcamera'")
```
revisa la tabla de troubleshooting del paso 3. Casi siempre el sistema operativo es Trixie y la versión de Captua es anterior a la 0.4.0.

---

## Notas finales

- **No ejecutes todavía** `./scripts/install-service.sh` ni `./scripts/install-kiosk-service.sh` — son para el arranque automático en modo kiosko de producción final, no para desarrollo/pruebas.
- El overlay `docker-compose.pi.yml` es requerido en Pi: bind-mountea Postgres en `/var/lib/captua/db/postgres` (en vez del volumen nombrado `postgres_data` de la compose base) y agrega el reverse proxy de Nginx.
