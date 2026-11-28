"""Zero 3W Waveshare 16239 profile on the dedicated DSI1/TWI12 connector."""
from uart_routes import cells, enabled, strings

STOCK = "waveshare-16239"
DSI = "/soc@3000000/dsi1@5508000"
TCON = "/soc@3000000/tcon1@5502000"
PHY = "/soc@3000000/phy@5509000"
TWI = "/soc@3000000/twi@251C000"
VIRTUAL = DSI + "/panel@0"
PANEL = "/panel-waveshare-16239"
MCU = TWI + "/regulator@45"
TOUCH = TWI + "/touchscreen@38"
MODEL = "Waveshare 16239 · 800×480 · DSI1 ×1"


def active(tree, path):
    return path in tree and enabled(tree, path)


def status(tree):
    if active(tree, DSI):
        return MODEL if active(tree, PANEL) else "Другой профиль DSI1"
    return "Выключен"


def clients(tree):
    return {n for n, p in tree.items() if n.rpartition("/")[0] == TWI and enabled(tree, n)
            and cells(p.get("reg", b"")) in ([0x38], [0x45])}


def validate(tree):
    compatible = {PANEL:"allwinner,panel-dsi", MCU:"raspberrypi,7inch-touchscreen-panel-regulator",
                  TOUCH:"edt,edt-ft5506", VIRTUAL:"allwinner,virtual-panel", DSI:"allwinner,dsi1",
                  TCON:"allwinner,tcon-lcd", PHY:"allwinner,sunxi-dsi-combo-phy1,sun60iw2"}
    if any(not active(tree, n) or c not in strings(tree[n]["compatible"]) for n,c in compatible.items()):
        raise ValueError("Неполный маршрут DSI1, панели или TWI12 для Waveshare 16239.")
    if active(tree, "/dsi_panel@1") or active(tree, TWI + "/touchscreen@14") or clients(tree) != {MCU, TOUCH}:
        raise ValueError("Другой дисплей или клиент TWI12 занимает маршрут Waveshare 16239.")
    for left, right in (
        (TCON+"/ports/port@1/endpoint@0", DSI+"/ports/port@0/endpoint@1"),
        (DSI+"/ports/port@1/endpoint", VIRTUAL+"/ports/port@0/endpoint@0"),
        (VIRTUAL+"/ports/port@1/endpoint@0", PANEL+"/port/endpoint"),
    ):
        if any(not active(tree,a) or tree[a].get("remote-endpoint") != tree[b]["phandle"]
               for a,b in ((left,right),(right,left))):
            raise ValueError("Разрыв маршрута TCON1 → DSI1 → Waveshare 16239.")
    panel, mcu = tree[PANEL], tree[MCU]["phandle"]
    timing = tree[PANEL + "/display-timings/timing0"]
    if (panel.get("backlight") != mcu or panel.get("power0-supply") != mcu
            or tree[DSI].get("phys") != tree[PHY]["phandle"]
            or panel.get("enable0-gpios") != mcu + bytes(8)
            or tree[TOUCH].get("vcc-supply") != mcu
            or any(cells(panel.get(key,b"")) != [value] for key,value in
                   (("dsi,lanes",1),("dsi,format",0),("dsi,flags",0x815)))
            or tree[PANEL+"/display-timings"].get("native-mode") != timing["phandle"]
            or any(cells(timing.get(key,b"")) != [value] for key,value in
                   (("hactive",800),("vactive",480),("clock-frequency",25979400)))):
        raise ValueError("Профиль Waveshare 16239 переопределён в дереве устройств.")
