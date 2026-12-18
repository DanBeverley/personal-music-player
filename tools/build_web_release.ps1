param([switch]$VerifyOnly)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$settings = @{}
$envPath = Join-Path $root '.env'
if (Test-Path -LiteralPath $envPath) {
    foreach ($line in Get-Content -LiteralPath $envPath) {
        if ($line -match '^\s*(SUPABASE_URL|SUPABASE_ANON_KEY)\s*=\s*([^#]+)') {
            $settings[$Matches[1]] = $Matches[2].Trim().Trim('"', "'")
        }
    }
}
foreach ($name in 'SUPABASE_URL', 'SUPABASE_ANON_KEY') {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) { $settings[$name] = $value.Trim() }
}
# Only public browser settings may enter the compiled bundle.
if ($settings.SUPABASE_URL -notmatch '^https://[a-z0-9-]+\.supabase\.co/?$' -or
    $settings.SUPABASE_ANON_KEY -notmatch '^sb_publishable_[a-zA-Z0-9_-]+$') {
    throw 'Set SUPABASE_URL and the public sb_publishable_ key in SUPABASE_ANON_KEY.'
}

Push-Location (Join-Path $root 'app')
try {
    if (!$VerifyOnly) {
        $defines = Join-Path ([IO.Path]::GetTempPath()) ("neatie-" + [guid]::NewGuid() + ".json")
        try {
            [IO.File]::WriteAllText($defines, ($settings | ConvertTo-Json -Compress))
            flutter build web --release --no-pub "--dart-define-from-file=$defines" `
                --dart-define=NEATIE_DEMAND_DRIVEN=true --dart-define=NEATIE_HLS_PRIMARY=true `
                --dart-define=NEATIE_INDEXED_AUDIO_WINDOW=true --dart-define=NEATIE_PLAYBACK_METRICS=true
            if ($LASTEXITCODE -ne 0) { throw 'Flutter web build failed.' }
        } finally {
            if (Test-Path -LiteralPath $defines) { Remove-Item -LiteralPath $defines }
        }
    }
    $bundle = Get-Content -LiteralPath 'build/web/main.dart.js' -Raw -Encoding UTF8
    foreach ($name in $settings.Keys) {
        if (!$bundle.Contains($settings[$name])) { throw "Missing or incorrect $name in web bundle." }
    }
    Write-Output 'Verified Supabase configuration in the web release.'
} finally {
    Pop-Location
}
