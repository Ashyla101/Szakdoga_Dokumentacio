$ErrorActionPreference = 'Stop'
$taskRoot = (Get-Location).Path
$htmlPath = Join-Path $taskRoot 'tmp\irodalom_segedlet.html'
$docxPath = Join-Path $taskRoot 'output\irodalom_segedlet\Irodalomkutatasi_segedlet.docx'
$pdfPath = Join-Path $taskRoot 'tmp\Irodalomkutatasi_segedlet.pdf'
$word = $null
$doc = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($htmlPath, $false, $false)
    Write-Output 'Opened'
    $doc.PageSetup.PageWidth = 612
    $doc.PageSetup.PageHeight = 792
    $doc.PageSetup.TopMargin = 72
    $doc.PageSetup.BottomMargin = 72
    $doc.PageSetup.LeftMargin = 72
    $doc.PageSetup.RightMargin = 72
    $doc.Content.Font.Name = 'Times New Roman'
    Write-Output 'Page and font set'
    $doc.Styles.Item(-1).Font.Size = 12
    $doc.Styles.Item(-1).ParagraphFormat.SpaceAfter = 6
    $doc.Styles.Item(-1).ParagraphFormat.LineSpacingRule = 5
    $doc.Styles.Item(-1).ParagraphFormat.LineSpacing = 13.2
    foreach ($styleId in @(-2,-3)) {
        $doc.Styles.Item($styleId).Font.Name = 'Times New Roman'
        $doc.Styles.Item($styleId).Font.Color = 0
        $doc.Styles.Item($styleId).ParagraphFormat.KeepWithNext = -1
    }
    Write-Output 'Styles set'
    for ($tableIndex = 1; $tableIndex -le $doc.Tables.Count; $tableIndex++) {
        $table = $doc.Tables.Item($tableIndex)
        $table.Rows.AllowBreakAcrossPages = 0
        $table.Rows.Item(1).HeadingFormat = -1
    }
    Write-Output 'Tables set'
    $footer = $doc.Sections.Item(1).Footers.Item(1).Range
    $footer.ParagraphFormat.Alignment = 1
    $footer.Font.Name = 'Times New Roman'
    $footer.Font.Size = 10
    [void]$footer.Fields.Add($footer, 33)
    $doc.Repaginate()
    Write-Output 'Repaginated'
    $doc.SaveAs2($docxPath, 16)
    $doc.ExportAsFixedFormat($pdfPath, 17)
    [pscustomobject]@{Pages=$doc.ComputeStatistics(2);Words=$doc.ComputeStatistics(0);Hyperlinks=$doc.Hyperlinks.Count;Tables=$doc.Tables.Count;Docx=$docxPath;Pdf=$pdfPath} | ConvertTo-Json
}
finally {
    if ($null -ne $doc) { $doc.Close(0) }
    if ($null -ne $word) { $word.Quit() }
}
