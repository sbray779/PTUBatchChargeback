# Deploy Function App Code
# This script deploys the Function App code to Azure

param(
    [Parameter(Mandatory=$false)]
    [ValidateSet("dev", "staging", "prod")]
    [string]$Environment = "dev",
    
    [Parameter(Mandatory=$false)]
    [string]$FunctionAppName = ""
)

$ErrorActionPreference = "Stop"

# Derive function app name if not provided
if ([string]::IsNullOrEmpty($FunctionAppName)) {
    $FunctionAppName = "func-batch-chargeback-$Environment"
}

$FunctionAppPath = "$PSScriptRoot\..\function-app"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Function App Deployment" -ForegroundColor Cyan
Write-Host "Function App: $FunctionAppName" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# Check if Azure CLI is installed
if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    Write-Error "Azure CLI is not installed. Please install it first."
    exit 1
}

# Check if func core tools is installed
if (-not (Get-Command func -ErrorAction SilentlyContinue)) {
    Write-Host "Azure Functions Core Tools not found. Installing..." -ForegroundColor Yellow
    npm install -g azure-functions-core-tools@4 --unsafe-perm true
}

# Check Azure login
Write-Host "`nChecking Azure login status..." -ForegroundColor Yellow
$azAccountJson = az account show 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Not logged in to Azure. Running 'az login'..." -ForegroundColor Yellow
    az login
}

# Change to function app directory
Push-Location -Path $FunctionAppPath

try {
    # Create virtual environment if it doesn't exist
    if (-not (Test-Path ".venv")) {
        Write-Host "`nCreating virtual environment..." -ForegroundColor Yellow
        python -m venv .venv
    }

    # Activate virtual environment and install dependencies
    Write-Host "`nInstalling dependencies..." -ForegroundColor Yellow
    & .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt

    # Deploy to Azure
    Write-Host "`nDeploying to Azure Functions..." -ForegroundColor Yellow
    func azure functionapp publish $FunctionAppName --python

    if ($LASTEXITCODE -eq 0) {
        Write-Host "`n========================================" -ForegroundColor Green
        Write-Host "Function App Deployment Complete!" -ForegroundColor Green
        Write-Host "========================================" -ForegroundColor Green
        
        # Get function app URL
        $functionUrl = az functionapp show --name $FunctionAppName --query "defaultHostName" -o tsv
        Write-Host "Function App URL: https://$functionUrl" -ForegroundColor Cyan
    } else {
        Write-Error "Function app deployment failed"
        exit 1
    }
} finally {
    Pop-Location
}
