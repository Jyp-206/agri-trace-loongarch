P12_4 Board Local Demo Freeze

Directory on board:
  /root/project/preView_board_local_demo_freeze

Purpose:
  Manual demo package for:
  local P12_3 service -> Qt client -> camera preview -> front photo -> flip -> back photo -> upload -> real QR -> phone scan /view -> records -> reset.

P17 laptop public traceability mode:
  The Qt client should still point to the board local service:
    server_base_url=http://127.0.0.1:8080
  The board local service keeps camera snapshot and raw USB printing local, but when /complete is called it can sync the current front/back photos to the laptop P17 service and return the laptop public QR PNG.

  Current verified laptop LAN URL:
    http://192.168.1.16:18080
  Current verified public QR base URL is configured on the laptop service:
    https://YOUR-STABLE-PUBLIC-URL

  Start P17 sync mode manually:
    P17_LAPTOP_BASE_URL=http://192.168.1.16:18080 P17_SYNC_REQUIRED=1 ./onekey_start_board_local_demo.sh

  In this mode the printed QR must point to the public ngrok HTTPS URL returned by the laptop service, not to 192.168.x.x.

Cold-start systemd mode:
  Install:
    ./install_board_local_systemd_service.sh
  After reboot, both services should be enabled and active:
    systemctl is-enabled board-local-demo.service
    systemctl is-active board-local-demo.service
    systemctl is-enabled board-local-client.service
    systemctl is-active board-local-client.service
  Board readiness check:
    ./cold_start_check.sh
  Expected final line:
    COLD_START_STATUS=PASS

Manual fallback start order:
  1. cd /root/project/preView_board_local_demo_freeze
  2. systemctl restart board-local-demo.service
  3. systemctl restart board-local-client.service
  4. If systemd is unavailable, run:
       ./onekey_start_board_local_demo.sh
       ./run_board_local_client.sh

Stop order:
  1. systemctl stop board-local-client.service
  2. systemctl stop board-local-demo.service
  3. If manually started, press Ctrl+C in the Qt client terminal and run ./stop_board_local_service.sh.

Acceptance checklist:
  - Service starts and listens on 127.0.0.1:8080 / 0.0.0.0:8080.
  - Board time is valid in ./status_board_local_service.sh as TIME_STATUS=PASS.
  - status script snapshot check passes.
  - Qt LCD camera preview appears.
  - Front photo -> flip -> back photo -> upload works.
  - complete returns a real QR and Qt displays it.
  - In P17 mode, complete syncs to laptop and returns a public QR.
  - Phone scans QR from LCD/print using mobile data.
  - Public /view page opens and shows both uploaded photos.
  - records query works.
  - reset works.

Known limits:
  - DP26/CUPS is not used.
  - /print uses GP-2120TU TSPL raw printing on /dev/usb/lp0.
  - QR URL IP may change when hotspot/network changes.
  - P17 ngrok free URL can change when the tunnel restarts; do not print official labels until the current public URL is verified by phone mobile data.
  - If board IP changes, start service with:
      P12_3_PUBLIC_BASE_URL=http://<board-ip>:8080 ./onekey_start_board_local_demo.sh
  - If the camera snapshot fails with libpng/GLIBC errors, run:
      ./ensure_fswebcam_wrapper.sh
  - If TIME_STATUS=STALE or records show a 2024 timestamp, run one of:
      ./sync_board_time.sh "2026-05-15 15:00:00"
      P12_3_TIME_EPOCH=<unix_epoch_seconds> ./sync_board_time.sh
    The service also runs ./sync_board_time.sh --best-effort at startup.

Autostart:
  - Preferred systemd install:
      ./install_board_local_systemd_service.sh
  - Preferred systemd remove:
      ./uninstall_board_local_systemd_service.sh
  - Legacy init fallback only when systemd is unavailable:
      ./install_board_local_autostart.sh
      /etc/init.d/S95board-local-demo restart
      /etc/init.d/S95board-local-demo status
      ./uninstall_board_local_autostart.sh

Stable rollback:
  - Stable P08 directory remains:
      /root/project/preView_query_http_test
  - This demo package must not overwrite that directory.
