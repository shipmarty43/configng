module_options+=(
    ["module_cvbs,feature"]="module_cvbs"
    ["module_cvbs,desc"]="Zero 2W HDMI and composite video profiles"
    ["module_cvbs,group"]="Hardware"
    ["module_cvbs,status"]="Preview"
)

_cvbs_io() { "${script_dir:-/usr/bin}/opi-board-io" cvbs "$@"; }

module_cvbs() {
    local state summary choice output rc=0
    case ${1:-select} in
        status|undo) _cvbs_io "$1"; return ;;
        hdmi|pal|ntsc) _cvbs_io set "$1"; return ;;
        select) ;;
        *) return 2 ;;
    esac
    state=$(_cvbs_io status) || return 1
    summary=$(jq -r '"DRM: " + ((.connectors | join(", ")) | if .=="" then "no connector registered" else . end) +
        "\nLive TV standard: " + ([.tv_standards[] // "unknown"] | join(", ") | if .=="" then "unavailable" else . end) +
        "\nNext boot: " + .selected + "\nPrevious: " + (.previous // "none") +
        "\nPWM + CVBS kernel: " + (if .kernel_ready then "ready" else "unavailable" end)' <<<"$state") || return 1
    choice=$(dialog_menu 'Zero 2W video output' "$summary" 18 76 5 -- hdmi 'HDMI at next boot' pal 'Composite PAL, 576i' ntsc 'Composite NTSC, 480i' undo 'Restore previous boot profile') || return 0
    case $choice in hdmi|pal|ntsc|undo) ;; *) return 0 ;; esac
    output=$(module_cvbs "$choice" 2>&1) || rc=$?
    dialog_msgbox 'Video output at next boot' "$output" 12 76
    return "$rc"
}
