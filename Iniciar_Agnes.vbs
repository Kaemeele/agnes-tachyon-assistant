Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir
venvPythonw = baseDir & "\.venv\Scripts\pythonw.exe"
If fso.FileExists(venvPythonw) Then
    pythonwPath = venvPythonw
Else
    pythonwPath = "pythonw.exe"
    Set execObj = shell.Exec("cmd /c where pythonw 2>nul")
    If Not execObj.StdOut.AtEndOfStream Then
        firstLine = Trim(execObj.StdOut.ReadLine())
        If firstLine <> "" Then
            pythonwPath = firstLine
        End If
    End If
End If
shell.Run """" & pythonwPath & """ main.py", 0, False
