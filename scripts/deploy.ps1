# Deploy Batch Chargeback Infrastructure
# This script deploys all infrastructure using Terraform

param(
    [Parameter(Mandatory=$false)]
    [ValidateSet("dev", "staging", "prod")]
    [string]$Environment = "dev",
    
    [Parameter(Mandatory=$false)]
    [switch]$PlanOnly,
    
    [Parameter(Mandatory=$false)]
    [switch]$Destroy
)

$ErrorActionPreference = "Stop"

# Change to terraform directory
Push-Location -Path "$PSScriptRoot\..\terraform"

try {
    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host "Batch Chargeback Infrastructure Deploy" -ForegroundColor Cyan
    Write-Host "Environment: $Environment" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Cyan

    # Check if terraform is installed
    if (-not (Get-Command terraform -ErrorAction SilentlyContinue)) {
        Write-Error "Terraform is not installed. Please install Terraform first."
        exit 1
    }

    # Check Azure login
    Write-Host "`nChecking Azure login status..." -ForegroundColor Yellow
    $azAccount = az account show 2>$null | ConvertFrom-Json
    if (-not $azAccount) {
        Write-Host "Not logged in to Azure. Running 'az login'..." -ForegroundColor Yellow
        az login
    } else {
        Write-Host "Logged in as: $($azAccount.user.name)" -ForegroundColor Green
        Write-Host "Subscription: $($azAccount.name)" -ForegroundColor Green
    }

    # Initialize Terraform
    Write-Host "`nInitializing Terraform..." -ForegroundColor Yellow
    terraform init

    # Validate configuration
    Write-Host "`nValidating Terraform configuration..." -ForegroundColor Yellow
    terraform validate
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Terraform validation failed"
        exit 1
    }

    # Check for tfvars file
    $tfvarsFile = "terraform.tfvars"
    if (-not (Test-Path $tfvarsFile)) {
        Write-Warning "terraform.tfvars not found. Please create it from terraform.tfvars.example"
        Write-Host "Copy and edit: cp terraform.tfvars.example terraform.tfvars" -ForegroundColor Yellow
    }

    if ($Destroy) {
        Write-Host "`n⚠️  DESTROYING infrastructure for $Environment..." -ForegroundColor Red
        $confirm = Read-Host "Are you sure? Type 'yes' to confirm"
        if ($confirm -eq "yes") {
            terraform destroy -var="environment=$Environment"
        } else {
            Write-Host "Destroy cancelled." -ForegroundColor Yellow
        }
    } else {
        # Plan
        Write-Host "`nCreating Terraform plan..." -ForegroundColor Yellow
        terraform plan -var="environment=$Environment" -out="tfplan-$Environment"

        if ($PlanOnly) {
            Write-Host "`nPlan complete. Review the plan above." -ForegroundColor Green
            Write-Host "To apply, run: .\deploy.ps1 -Environment $Environment" -ForegroundColor Cyan
        } else {
            # Apply
            Write-Host "`nApplying Terraform plan..." -ForegroundColor Yellow
            terraform apply "tfplan-$Environment"

            if ($LASTEXITCODE -eq 0) {
                Write-Host "`n========================================" -ForegroundColor Green
                Write-Host "Deployment Complete!" -ForegroundColor Green
                Write-Host "========================================" -ForegroundColor Green

                # Show outputs
                Write-Host "`nOutputs:" -ForegroundColor Cyan
                terraform output
            } else {
                Write-Error "Terraform apply failed"
                exit 1
            }
        }
    }
} finally {
    Pop-Location
}
