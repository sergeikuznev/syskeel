VERSION 1.0 CLASS
BEGIN
  MultiUse = -1  'True
END
Attribute VB_Name = "GlbWatcher"
Attribute VB_GlobalNameSpace = False
Attribute VB_Creatable = False
Attribute VB_PredeclaredId = False
Attribute VB_Exposed = False
' Watches the active assembly. After each save (Ctrl/Cmd+S) it also writes a .glb
' to the folder in the assembly's custom property "GLB folder".
' Assemblies without that property are left alone.
Option Explicit

Public swApp As SldWorks.SldWorks
Private WithEvents swAssy As SldWorks.AssemblyDoc
Private current As Object
Private busy As Boolean
Public Pending As Boolean   ' set on save; the main loop exports once the save has finished

Public Sub Start(app As SldWorks.SldWorks)
    Set swApp = app
    Status "GLB export on"
End Sub

' Called by the main loop: follow whichever document is active (no reliance on events for this)
Public Sub Track()
    Dim m As Object
    Set m = swApp.ActiveDoc
    If m Is current Then Exit Sub
    Set current = m
    If m Is Nothing Then
        Set swAssy = Nothing
    ElseIf m.GetType = 2 Then          ' 2 = assembly
        Set swAssy = m
        Status "GLB export on: " & m.GetTitle
    Else
        Set swAssy = Nothing
    End If
End Sub

Private Function swAssy_FileSavePostNotify(ByVal saveType As Long, ByVal FileName As String) As Long
    If Not busy Then Pending = True
End Function

Public Sub ExportNow()
    Pending = False
    If swAssy Is Nothing Then Exit Sub
    busy = True
    ExportGlb swAssy
    busy = False
End Sub

Private Sub ExportGlb(m As SldWorks.ModelDoc2)
    Dim folder As String, resolved As String, outPath As String, title As String
    Dim errs As Long, warns As Long
    m.Extension.CustomPropertyManager("").Get4 "GLB folder", False, folder, resolved
    If Trim(resolved) = "" Then Exit Sub
    If Right(resolved, 1) <> "\" Then resolved = resolved & "\"
    If Dir(resolved, vbDirectory) = "" Then
        swApp.SendMsgToUser2 "GLB export: folder not found" & vbCrLf & resolved, 2, 2
        Exit Sub
    End If
    title = m.GetTitle
    If InStr(title, ".") > 0 Then title = Left(title, InStrRev(title, ".") - 1)
    outPath = resolved & title & ".glb"
    ' export to the local temp folder first (exporters can fail on a network drive), then copy
    Dim tmp As String
    tmp = Environ("TEMP") & "\" & title & ".glb"
    On Error Resume Next
    Kill tmp
    On Error GoTo 0
    Status "GLB export: writing " & title & ".glb ..."
    ' 0 = current version, 1 = silent. SOLIDWORKS can report failure for .glb even when it
    ' wrote the file, so success is judged by the file being there.
    m.Extension.SaveAs3 tmp, 0, 1, Nothing, Nothing, errs, warns
    If Dir(tmp) = "" Then
        swApp.SendMsgToUser2 "GLB export failed (error " & errs & ", warning " & warns & ")" & vbCrLf & outPath, 2, 2
        Status "GLB export failed"
        Exit Sub
    End If
    On Error Resume Next
    FileCopy tmp, outPath
    If Err.Number <> 0 Then
        swApp.SendMsgToUser2 "GLB copy failed: " & Err.Description & vbCrLf & outPath, 2, 2
        Status "GLB copy failed"
    Else
        Status "GLB saved " & Format(Now, "hh:nn:ss") & ": " & outPath
    End If
    On Error GoTo 0
End Sub

Private Sub Status(t As String)
    On Error Resume Next
    swApp.Frame.SetStatusBarText t
End Sub
