$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$install = Join-Path $env:LOCALAPPDATA 'V380CCTV\app'
$loader = Join-Path $install 'WebView2Loader.dll'
$version = '1.0.3537.50'
$runtimeId = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
function Test-MicrosoftSignature([string]$path) {
    $sig = Get-AuthenticodeSignature -LiteralPath $path
    return ($sig.Status -eq 'Valid' -and $sig.SignerCertificate.Subject -match 'CN=Microsoft Corporation(?:,|$)')
}
function Test-Runtime {
    foreach ($root in @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients',
                        'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients',
                        'HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients')) {
        $pv = (Get-ItemProperty -LiteralPath (Join-Path $root $runtimeId) -Name pv -ErrorAction SilentlyContinue).pv
        if ($pv -and $pv -ne '0.0.0.0') { return $true }
    }
    return $false
}
$tmp = Join-Path $env:TEMP ('V380CCTV-WebView2-' + [guid]::NewGuid().ToString('N'))
try {
    New-Item -ItemType Directory -Force -Path $install, $tmp | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    if (-not (Test-Path -LiteralPath $loader) -or -not (Test-MicrosoftSignature $loader)) {
        Write-Host 'Downloading the official Microsoft WebView2 SDK loader...'
        $pkg = Join-Path $tmp 'sdk.nupkg'
        $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $pkg -TimeoutSec 90
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($pkg)
        $downloaded = Join-Path $tmp 'WebView2Loader.dll'
        try {
            $entry = $zip.GetEntry('runtimes/win-x64/native/WebView2Loader.dll')
            if (-not $entry) { $entry = $zip.GetEntry('build/native/x64/WebView2Loader.dll') }
            if (-not $entry) { throw 'The expected x64 SDK loader was not found.' }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$downloaded,$true)
        } finally { $zip.Dispose() }
        if (-not (Test-MicrosoftSignature $downloaded)) { throw 'SDK loader Microsoft signature could not be verified.' }
        Copy-Item -LiteralPath $downloaded -Destination $loader -Force
    }
    if (-not (Test-Runtime)) {
        Write-Host 'Installing the official Microsoft Edge WebView2 Runtime...'
        $bootstrap = Join-Path $tmp 'MicrosoftEdgeWebview2Setup.exe'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $bootstrap -TimeoutSec 90
        if (-not (Test-MicrosoftSignature $bootstrap)) { throw 'Runtime installer Microsoft signature could not be verified.' }
        $proc = Start-Process -FilePath $bootstrap -ArgumentList '/silent','/install' -Wait -PassThru
        if (-not (Test-Runtime)) { throw "WebView2 Runtime installation did not complete (exit $($proc.ExitCode))." }
    }
    Write-Host 'Embedded browser is ready.'
    exit 0
} catch {
    Write-Host "Browser setup failed: $($_.Exception.Message)"
    Write-Host 'Camera viewing still works. Run Install-Browser.cmd to retry.'
    exit 1
} finally {
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
