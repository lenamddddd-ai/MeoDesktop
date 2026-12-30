Option Explicit

Dim fso, shell, scriptDir, pythonwPath, appPath, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonwPath = fso.BuildPath(scriptDir, ".venv_concho\Scripts\pythonw.exe")
appPath = fso.BuildPath(scriptDir, "concho.py")

If Not fso.FileExists(pythonwPath) Then
    MsgBox "Khong tim thay pythonw.exe tai:" & vbCrLf & pythonwPath & vbCrLf & vbCrLf & _
           "Vui long kiem tra lai moi truong ao namle\.venv_concho.", _
           vbCritical, "ConCho YouTube Control - Loi"
    WScript.Quit 1
End If

If Not fso.FileExists(appPath) Then
    MsgBox "Khong tim thay file:" & vbCrLf & appPath, _
           vbCritical, "ConCho YouTube Control - Loi"
    WScript.Quit 1
End If

' Launch completely hidden (windowStyle = 0, waitOnReturn = False): zero CMD & zero webcam window
cmd = """" & pythonwPath & """ """ & appPath & """ --mode youtube --hidden"
shell.Run cmd, 0, False
