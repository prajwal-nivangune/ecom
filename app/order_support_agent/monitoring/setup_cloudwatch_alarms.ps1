#Requires -Version 5.1
<#
.SYNOPSIS
  Create CloudWatch metric filters and alarms for identity audit denials.

.PARAMETER LogGroupName
  AgentCore runtime (or Lambda) CloudWatch log group name.

.PARAMETER Region
  AWS region (default us-west-2).

.PARAMETER Namespace
  Custom metric namespace.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$LogGroupName,

    [string]$Region = "us-west-2",

    [string]$Namespace = "Ecommerce/OrderSupportAgent/Identity"
)

$ErrorActionPreference = "Stop"

Write-Host "Creating metric filters on $LogGroupName ($Region)..."

# AUDIT lines are plain text: AUDIT {"action":"invocation_rejected",...}
aws logs put-metric-filter `
    --region $Region `
    --log-group-name $LogGroupName `
    --filter-name "OrderSupport-InvocationRejected" `
    --filter-pattern '"invocation_rejected"' `
    --metric-transformations "metricName=InvocationRejected,metricNamespace=$Namespace,metricValue=1,defaultValue=0" | Out-Null

aws logs put-metric-filter `
    --region $Region `
    --log-group-name $LogGroupName `
    --filter-name "OrderSupport-AccessDenied" `
    --filter-pattern '"access_denied"' `
    --metric-transformations "metricName=AccessDenied,metricNamespace=$Namespace,metricValue=1,defaultValue=0" | Out-Null

Write-Host "Creating alarms..."

aws cloudwatch put-metric-alarm `
    --region $Region `
    --alarm-name "OrderSupport-InvocationRejected" `
    --alarm-description "Agent invoke rejected due to unverified identity" `
    --namespace $Namespace `
    --metric-name "InvocationRejected" `
    --statistic Sum `
    --period 300 `
    --evaluation-periods 1 `
    --threshold 1 `
    --comparison-operator GreaterThanOrEqualToThreshold `
    --treat-missing-data notBreaching | Out-Null

aws cloudwatch put-metric-alarm `
    --region $Region `
    --alarm-name "OrderSupport-AccessDenied" `
    --alarm-description "Cross-customer or unauthorized tool access denied" `
    --namespace $Namespace `
    --metric-name "AccessDenied" `
    --statistic Sum `
    --period 300 `
    --evaluation-periods 1 `
    --threshold 1 `
    --comparison-operator GreaterThanOrEqualToThreshold `
    --treat-missing-data notBreaching | Out-Null

Write-Host "Done. Namespace=$Namespace LogGroup=$LogGroupName"
