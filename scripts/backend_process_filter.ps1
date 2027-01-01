# Selects this app's own backend processes from a Win32_Process list, so start_backend.ps1 stops only a
# previous instance of this backend. A process qualifies only when its executable is this repo's runtime
# python (case-insensitive path match) and its command line runs exactly main.py. Another project's
# `python main.py` (for example a different app's backend on another port) has a different executable
# and is never selected; records without an ExecutablePath (not inspectable) are skipped.
# Tested by backend/tests/test_start_backend_kill_filter.py.

function Select-OwnBackendProcess {
    param(
        [object[]]$Processes,
        [Parameter(Mandatory = $true)][string]$PythonPath
    )
    foreach ($proc in $Processes) {
        if (-not $proc) { continue }
        $exe = [string]$proc.ExecutablePath
        $cmd = [string]$proc.CommandLine
        if (-not $exe -or -not $cmd) { continue }
        if ($exe -ine $PythonPath) { continue }
        # First token is the (optionally quoted) interpreter; the only argument must be main.py.
        if ($cmd -match '^\s*(?:"[^"]*"|\S+)\s+main\.py\s*$') { $proc }
    }
}
