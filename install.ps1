# Подключает скилл field-notes к Claude Code и Codex CLI: junction из этого репозитория
# в ~/.claude/skills/field-notes и ~/.codex/skills/field-notes. Одна копия, два агента.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1          подключить туда, где найден каталог агента
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Force   заменить существующие ссылки
#
# Настоящую папку установщик не удаляет никогда, даже с -Force. Файл сохранён в UTF-8 с BOM: без него
# Windows PowerShell 5.1 читает кириллицу в системной кодировке и не может разобрать скрипт.
param([switch]$Force)

$ErrorActionPreference = 'Stop'

# Папка, на которую указывает путь: у ссылки — её цель, у настоящей папки — она сама
function Get-RealPath($item) {
    $path = if ($item.LinkType) { @($item.Target)[0] } else { $item.FullName }
    "$path".TrimEnd('\')
}

$src = Get-RealPath (Get-Item -LiteralPath $PSScriptRoot -Force)
# агенты и Python живут в USERPROFILE; $HOME в PowerShell 5.1 собирается из HOMEDRIVE и HOMEPATH
$home_ = $env:USERPROFILE
if (-not $home_) { $home_ = $HOME }
$failed = $false

$targets = @(
    (Join-Path $home_ '.claude\skills\field-notes'),
    (Join-Path $home_ '.codex\skills\field-notes')
)

foreach ($dst in $targets) {
    $parent = Split-Path $dst -Parent
    $agent = Split-Path (Split-Path $parent -Parent) -Leaf
    if (-not (Test-Path (Split-Path $parent -Parent))) {
        Write-Host "- $agent не установлен, пропускаю"
        continue
    }
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    $item = Get-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue   # видит и ссылку в никуда
    if ($item) {
        if ((Get-RealPath $item) -eq $src) {
            Write-Host "= ${agent}: уже на месте ($dst)"
            continue
        }
        if (-not $item.LinkType) {
            Write-Host "! $dst — настоящая папка, а не ссылка: не трогаю, в ней могут быть твои правки."
            Write-Host "  Переименуй или удали её сам и запусти установщик ещё раз."
            $failed = $true
            continue
        }
        if (-not $Force) {
            Write-Host "! $dst — ссылка в другое место; чтобы заменить её, запусти с -Force"
            $failed = $true
            continue
        }
        $item.Delete()   # удаляет саму ссылку, не то, куда она ведёт
    }
    New-Item -ItemType Junction -Path $dst -Target $src | Out-Null
    Write-Host "+ $agent -> $dst"
}

# Хранилище заметок: общее для всех агентов, по умолчанию ~/.claude/field-notes
$root = $env:FIELD_NOTES_DIR
if (-not $root) {
    $claudeRoot = Join-Path $home_ '.claude\field-notes'
    $codexRoot = Join-Path $home_ '.codex\field-notes'
    $root = if (Test-Path $claudeRoot) { $claudeRoot } elseif (Test-Path $codexRoot) { $codexRoot } else { $claudeRoot }
}
if (-not (Test-Path (Join-Path $root 'notes'))) {
    New-Item -ItemType Directory -Path (Join-Path $root 'notes') -Force | Out-Null
}
$index = Join-Path $root 'INDEX.md'
if (-not (Test-Path $index -PathType Leaf)) {
    # индекс с маркером генерации собирает fieldnotes.py; без Python — пустой файл, lint попросит index
    $py = $null
    $candidates = @(
        @{ Exe = 'py'; Args = @('-3') },
        @{ Exe = 'python3'; Args = @() },   # из WindowsApps — заглушка магазина, отсеется пробным запуском
        @{ Exe = 'python'; Args = @() }
    )
    foreach ($cand in $candidates) {
        try {
            & $cand.Exe @($cand.Args) -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>$null
            if ($LASTEXITCODE -eq 0) { $py = $cand; break }
        } catch {}
    }
    $script = Join-Path (Join-Path $src 'scripts') 'fieldnotes.py'
    if ($py) {
        & $py.Exe @($py.Args) $script init --root $root | Out-Null
    } else {
        "# Field Notes`n`nИндекс собирает ``fieldnotes.py index`` (нужен Python 3.9+).`n" | Set-Content -Path $index -Encoding utf8
        Write-Host "! Python 3.9+ не найден: поиск, индекс и lint работать не будут"
    }
    if (Test-Path $index -PathType Leaf) {
        Write-Host "+ создан $index"
    } else {
        Write-Host "! не удалось создать $index"
        $failed = $true
    }
}
Write-Host "хранилище заметок: $root"
if ($failed) { exit 1 }
