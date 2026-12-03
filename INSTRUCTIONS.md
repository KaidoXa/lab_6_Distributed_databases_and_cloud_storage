# Інструкція: AWS

## 1. Підготовка до розгортання в AWS

### 1.1 Облікові дані Learner Lab (на початку кожної сесії)
Learner Lab: **Start Lab**, **AWS Details, AWS CLI, Show**. У файл `%USERPROFILE%\.aws\credentials`:
```ini
[default]
aws_access_key_id = ...
aws_secret_access_key = ...
aws_session_token = ...
```

Ключ SSH: **AWS Details, SSH key, Download PEM** (`labsuser.pem`). Збереження у `%USERPROFILE%\.ssh\labsuser.pem`:
```powershell
$KEY = "$HOME\.ssh\labsuser.pem"
icacls $KEY /inheritance:r
icacls $KEY /grant:r "$($env:USERNAME):(R)"
```

### 1.2 Секрети
```powershell
$env:TF_VAR_db_password = -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 20 | ForEach-Object {[char]$_})
$env:TF_VAR_my_ip = "$((Invoke-RestMethod https://checkip.amazonaws.com).Trim())/32"
```

## 2. Розгортання

```powershell
cd terraform
terraform init
terraform apply -auto-approve
```
Після `Apply complete!` задайте змінні:
```powershell
$IP     = terraform output -raw shop_public_ip
$BUCKET = terraform output -raw s3_bucket_name
$RDS    = terraform output -raw rds_endpoint
cd ..
$URL = "http://${IP}:8080"
$WH   = aws ec2 describe-instances --filters "Name=tag:Name,Values=lab6-warehouse-ec2" "Name=instance-state-name,Values=running" --query "Reservations[0].Instances[0].PublicIpAddress" --output text
$BANK = aws ec2 describe-instances --filters "Name=tag:Name,Values=lab6-bank-ec2" "Name=instance-state-name,Values=running" --query "Reservations[0].Instances[0].PublicIpAddress" --output text
$SHOP = $IP

function rexec($ip, $cmd) { ssh -i $KEY -o StrictHostKeyChecking=accept-new ec2-user@$ip $cmd }
```

Перевірка готовності:
```powershell
rexec $SHOP "sudo cloud-init status --wait"
curl.exe -s -X POST "$URL/admin/reset"
curl.exe -s "$URL/state"
```

---

## 3. Прогін сценаріїв
### 1.1 Звичайна покупка
```powershell
curl.exe -s -X POST "$URL/admin/reset"
python order.py $URL u1
curl.exe -s "$URL/state"
aws s3 ls "s3://$BUCKET/receipts/"
```

### 1.2 Розпродаж (атомарна версія, потім наївна)
```powershell
# атомарна версія
curl.exe -s -X POST "$URL/admin/reset"
python run_load_test.py $URL
python check_state.py $URL                     # 10x201, 10x409, залишок 0, списано 10000

# наївна версія
rexec $WH "echo NAIVE_MODE=true | sudo tee /etc/warehouse.env; sudo systemctl restart warehouse"
curl.exe -s -X POST "$URL/admin/reset"
python run_load_test.py $URL
python check_state.py $URL                     # очікується: stock < 0, інваріанти порушено
rexec $WH "echo NAIVE_MODE=false | sudo tee /etc/warehouse.env; sudo systemctl restart warehouse"
```

### 1.3 Подвійне натискання
```powershell
python run_double_click.py $URL
```

### 2.1 Успішна транзакція і голос NO
```powershell
python run_scenario_21.py $URL
curl.exe -s "$URL/admin/tx?limit=2" | python -m json.tool
rexec $SHOP "sudo journalctl -u shop -n 30 --no-pager"
rexec $WH   "sudo journalctl -u warehouse -n 20 --no-pager"
rexec $BANK "sudo journalctl -u bank -n 20 --no-pager"
```

### 2.2 Учасник недоступний
```powershell
rexec $BANK "sudo systemctl stop bank"
python order.py $URL u3                                   # 503
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool # Склад ABORTED, Банк unavailable, status IN_PROGRESS
curl.exe -s "$URL/state"                                  # balances: bank_unavailable
rexec $BANK "sudo systemctl start bank"
Start-Sleep 10
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool # status RESOLVED, Банк ABORTED
curl.exe -s "$URL/state"
rexec $SHOP "sudo journalctl -u shop -n 20 --no-pager"
```

### 2.3 Збій координатора
```powershell
# вікно 1
rexec $SHOP "echo DECISION_DELAY=30 | sudo tee /etc/shop.env; sudo systemctl restart shop"
curl.exe -s -X POST "$URL/admin/reset"
```
```powershell
# вікно 2 (зависне на 30 с)
python order.py $URL u1
```
```powershell
# вікно 1: протягом 30 с
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool    # Склад і Банк PREPARED, decision STARTED, IN_PROGRESS
curl.exe -s "$URL/state"                                     # stock 9, u1 500 (ресурси утримано)
rexec $SHOP "sudo systemctl kill -s SIGKILL shop"
# вікно 2: відповіді немає. Чекаємо systemd перезапустить службу
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool    # decision ABORT, RESOLVED, обидва ABORTED
curl.exe -s "$URL/state"                                     # stock 10, u1 1500
rexec $SHOP "sudo journalctl -u shop -n 40 --no-pager"       # рядки [recovery] ... -> ABORT, RESOLVED
rexec $SHOP "echo DECISION_DELAY=0 | sudo tee /etc/shop.env; sudo systemctl restart shop"
```

### 2.4 Збій учасника після голосування
```powershell
# вікно 1
rexec $SHOP "echo DECISION_DELAY=30 | sudo tee /etc/shop.env; sudo systemctl restart shop"
curl.exe -s -X POST "$URL/admin/reset"
```
```powershell
# вікно 2 (зависне на 30 с)
python order.py $URL u1
```
```powershell
# вікно 1: через ~5 с після старту замовлення
rexec $BANK "sudo systemctl stop bank"
# дочекайтеся відповіді 201 у вікні 2, потім:
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool    # COMMIT, IN_PROGRESS, Склад COMMITTED, Банк unavailable
curl.exe -s "$URL/state"
ssh -i $KEY -o StrictHostKeyChecking=accept-new ec2-user@$SHOP
# В середені інстаншу магазину підставити відповідні змінні так, як змінні powershell не існують в інстансі
MYSQL_PWD="<PASSWORD>" mysql -h <rds_endpoint> -u admin -D bank -e "SELECT tx_id, user_id, amount, state FROM tx_reserve ORDER BY tx_id DESC LIMIT 1; SELECT user_id, balance FROM accounts WHERE user_id = 'u1';"
# зачекайте ~1 хвилину (координатор повторює commit кожні 5 с), потім:
rexec $BANK "sudo systemctl start bank"
Start-Sleep 10
curl.exe -s "$URL/admin/tx?limit=1" | python -m json.tool    # RESOLVED, обидва COMMITTED
curl.exe -s "$URL/state"                                     # u1 500
rexec $SHOP "sudo journalctl -u shop -n 40 --no-pager"       # рядки [recovery] ... resending ... RESOLVED
rexec $SHOP "echo DECISION_DELAY=0 | sudo tee /etc/shop.env; sudo systemctl restart shop"
```

### 2.5 Блокування
```powershell
# вікно 1
rexec $SHOP "echo DECISION_DELAY=0 | sudo tee /etc/shop.env; sudo systemctl restart shop"
curl.exe -s -X POST "$URL/admin/reset"
1..9 | ForEach-Object { python order.py $URL "u$_" }         # купуємо 9 станцій
curl.exe -s "$URL/state"                                     # stock 1
rexec $SHOP "echo DECISION_DELAY=60 | sudo tee /etc/shop.env; sudo systemctl restart shop"
```
```powershell
# вікно 2: зависає ~60 с, потім 201
python order.py $URL u10
```
```powershell
# вікно 3: протягом цих 60 с
python order.py $URL u11                                     # через 60 с прийде відповідь 409
```
```powershell
# вікно 1: поки обидва запити висять
curl.exe -s "$URL/admin/tx?limit=2" | python -m json.tool    # u10: Склад і Банк PREPARED
curl.exe -s "$URL/state"                                     # stock 0: станцію утримано
# Перевірка після завершення:
curl.exe -s "$URL/state"                                     # CONFIRMED 10, FAILED 1, stock 0
rexec $SHOP "echo DECISION_DELAY=0 | sudo tee /etc/shop.env; sudo systemctl restart shop"
```

### 2.6 Розпродаж через 2PC та без 2PC
```powershell
# варіант з 2PC
curl.exe -s -X POST "$URL/admin/reset"
python run_load_test.py $URL
python check_state.py $URL

# варіант без 2PC (послідовний резерв/списання з компенсацією)
curl.exe -s -X POST "$URL/admin/reset"
python run_load_test.py $URL --without-2pc
python check_state.py $URL
```

### Резервна копія (backup.sh)
```powershell
rexec $SHOP "ls /app/repo/backup.sh"           # Перевірка наявності скрипта в клоні репозиторію
ssh -i $KEY ec2-user@$SHOP                     # інтерактивна сесія на Магазині
```

У сесії на Магазині:
```bash
read -s -p "DB password: " DB_PASSWORD; export DB_PASSWORD; echo
bash /app/repo/backup.sh <RDS_ENDPOINT> admin <BUCKET>
exit
```

### Видалення
```powershell
cd terraform
terraform destroy -auto-approve
```