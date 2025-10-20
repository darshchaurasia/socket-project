# Socket Project Demo Commands

## Full Project Demo Commands

### Terminal 1 - Manager (Host 1)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 manager/main.py --port 67500 --verbose
```

### Terminal 2 - Disk 1 (Host 1)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name D1 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67501 --c-port 67502 --verbose
```

### Terminal 3 - Disk 2 (Host 2)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name BigD --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67503 --c-port 67504 --verbose
```

### Terminal 4 - Disk 3 (Host 2)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name GigD --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67505 --c-port 67506 --verbose
```

### Terminal 5 - Disk 4 (Host 3)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name Disk4 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67507 --c-port 67508 --verbose
```

### Terminal 6 - Disk 5 (Host 3)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name Disk5 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67509 --c-port 67510 --verbose
```

### Terminal 7 - Disk 6 (Host 4)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 disk/main.py --name Disk6 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67511 --c-port 67512 --verbose
```

### Terminal 8 - User 1 (Host 1)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 user/main.py --name User1 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67513 --c-port 67514 --verbose
```

### Terminal 9 - User 2 (Host 2)
```bash
cd /Users/darshchaurasia/Desktop/Fall\ 2025/CSE434/Socket\ Project\ -\ Milestone/socket-project
PYTHONPATH=. python3 user/main.py --name User2 --mgr-ip 127.0.0.1 --mgr-port 67500 --m-port 67515 --c-port 67516 --verbose
```

## Demo Sequence Commands

### Step 1: Configure DSS (User1)
```
configure-dss DSS1 3 1024
```

### Step 2: Copy files to DSS1 (User1)
```
copy samples/day-of-affirmation.txt 6286 User1
copy samples/in-flanders.txt 587 User1
copy samples/tale-of-two-cities.txt 760569 User1
```

### Step 3: List files (User1)
```
ls
```

### Step 4: Read file from DSS1 (User1)
```
read DSS1 samples/day-of-affirmation.txt User1
```

### Step 5: Configure second DSS (User2)
```
configure-dss DSS2 3 1024
```

### Step 6: Copy file to DSS2 (User2)
```
copy samples/wizard-of-oz.txt 12345 User2
```

### Step 7: List files (User2)
```
ls
```

### Step 8: Try to read file from DSS1 (User2) - Should fail
```
read DSS1 samples/in-flanders.txt User2
```

### Step 9: Simulate disk failure (User1)
```
disk-failure DSS1
```

### Step 10: Read file after disk failure (User1)
```
read DSS1 samples/day-of-affirmation.txt User1
```

### Step 11: Decommission DSS1 (User1)
```
decommission-dss DSS1
```

### Step 12: Decommission DSS2 (User2)
```
decommission-dss DSS2
```

### Step 13: Deregister all users and disks
```
deregister-user
```

## Notes for Demo:
- Use at least 4 distinct end-hosts as required
- Ensure font size is large enough to read easily
- Show well-labelled trace of messages
- Each terminal should be clearly visible
- Follow the exact sequence above for the 15-minute demo
