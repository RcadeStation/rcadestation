#!/bin/bash
# wjob.sh <secs> <shot-every> <eval-file> [pad|-] [server|localcores] [ENV=..;..]
ssh wintest "schtasks /end /tn rcade-test >nul 2>&1 & taskkill /f /im rcadestation.exe >nul 2>&1" 2>/dev/null
sleep 3
ssh wintest "(echo $1& echo $2& echo $3& echo ${4:--}& echo ${5:-server}& echo ${6:-})> C:\rcade-test\job.txt & C:\rcade-test\go.cmd" 2>/dev/null
