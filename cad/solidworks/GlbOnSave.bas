Attribute VB_Name = "GlbOnSave"
' Run once per SolidWorks session (or start SolidWorks with /m "...\GlbOnSave.swp").
' Stays running in the background; stop it with Tools > Macro > Stop or by closing SolidWorks.
Option Explicit

#If VBA7 Then
    Private Declare PtrSafe Sub Sleep Lib "kernel32" (ByVal ms As Long)
#Else
    Private Declare Sub Sleep Lib "kernel32" (ByVal ms As Long)
#End If

Dim watcher As GlbWatcher

Sub main()
    Set watcher = New GlbWatcher
    watcher.Start Application.SldWorks
    Do                     ' keeps the macro alive so it can hear the save events
        DoEvents
        watcher.Track
        If watcher.Pending Then watcher.ExportNow
        Sleep 150
    Loop
End Sub
