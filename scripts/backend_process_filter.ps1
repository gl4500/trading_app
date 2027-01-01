# Selects this checkout's own backend processes from a Win32_Process list, so start_backend.ps1 stops only a
# previous instance of THIS backend. A process qualifies only when:
#   - its executable is this repo's runtime python (case-insensitive path match), and
#   - its command line is exactly "<interpreter> <ScriptPath>", where ScriptPath is this checkout's absolute
#     backend\main.py (optionally quoted, case-insensitive), with no further arguments.
# The runtime python is shared by every checkout/worktree, and a relative `main.py` resolves against a working
# directory that Win32_Process does not expose. A relative launch therefore cannot be attributed to this
# checkout and is never selected (X-45): this script would rather leave an unidentified process running than
# stop another checkout's backend. (Separate, ledgered issue: backend/main.py's own startup currently frees
# :8000 with taskkill, independent of this filter.) Another project's `python main.py` has a different executable and is
# never selected. Records without an ExecutablePath (not inspectable) are skipped.
# Tested by backend/tests/test_start_backend_kill_filter.py.

function Select-OwnBackendProcess {
    param(
        [object[]]$Processes,
        [Parameter(Mandatory = $true)][string]$PythonPath,
        [Parameter(Mandatory = $true)][string]$ScriptPath
    )
    foreach ($proc in $Processes) {
        if (-not $proc) { continue }
        $exe = [string]$proc.ExecutablePath
        $cmd = [string]$proc.CommandLine
        if (-not $exe -or -not $cmd) { continue }
        if ($exe -ine $PythonPath) { continue }
        # First token is the (optionally quoted) interpreter; the single remaining argument is the script.
        if ($cmd -notmatch '^\s*(?:"[^"]*"|\S+)\s+(?:"([^"]+)"|(\S+))\s*$') { continue }
        $script = if ($Matches[1]) { $Matches[1] } else { $Matches[2] }
        if ($script -ieq $ScriptPath) { $proc }
    }
}
