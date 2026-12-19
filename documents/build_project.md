# Dựng Piano God trên một EC2

Bản triển khai này chạy phần App và Back-end trong [sơ đồ Piano God](https://drive.google.com/file/d/1ZDCd8HfSFSCotVJZj0McoPIzxAyvpnaw/view?usp=sharing) trên một máy Amazon Linux 2023. ECS Fargate, API Gateway, Cognito, RDS, pipeline S3 → SQS → Lambda và ML/Bedrock trong sơ đồ thuộc các bước mở rộng sau.

| Repo GitHub | Nhánh phát hành | Dịch vụ |
|---|---|---|
| Lindis0804/piano-god (thư mục piano-coach) | main | piano-api, Django/Gunicorn cổng 8000 nội bộ |
| Lindis0804/piano-god.front-end | main | piano-web, Caddy phục vụ React, sfizz và chuyển tiếp API |

```mermaid
flowchart LR
    A[GitHub Actions từng repo] -->|OIDC| B[ECR từng dịch vụ]
    A -->|SSM với digest| C[EC2]
    C -->|Pull| B
    U[Chrome localhost 8080] -->|SSM tunnel| W[Caddy trên EC2]
    W -->|Docker network piano| D[Django]
    D --> V[Ổ EBS /var/lib/piano]
```

Cấu hình mặc định dùng us-east-1, một t3.small, gp3 20 GiB mã hóa và IPv4 công cộng cho kết nối đi ra. EC2, IPv4, EBS, ECR và truyền dữ liệu có thể tính phí. Security group không mở cổng vào. Vì API upload chưa có xác thực, bản này dành cho người có quyền tạo phiên SSM. Dùng localhost để Chrome cho phép Web MIDI và AudioWorklet. Chưa cấp URL Internet công khai.

## 1. Chuẩn bị máy quản trị

Trên macOS, cài những công cụ còn thiếu. Session Manager plugin dùng khi mở đường hầm. Có thể dùng AWS CloudShell để tạo stack nếu máy cá nhân chưa có profile.

```bash
brew install awscli gh
brew install --cask session-manager-plugin
aws configure sso --profile piano-deploy
aws sso login --profile piano-deploy
export AWS_PROFILE=piano-deploy
export AWS_REGION=us-east-1
aws sts get-caller-identity
gh auth login --hostname github.com
```

Nếu dùng profile đã có thì chọn tên tương ứng và bỏ bước cấu hình SSO. Trên CloudShell dùng phiên AWS hiện tại và bỏ lệnh export AWS_PROFILE. Kiểm tra tài khoản AWS trước khi tạo tài nguyên. Tài khoản triển khai cần quyền CloudFormation, EC2/VPC, IAM (role, PassRole, instance profile, provider OIDC), ECR và SSM. User piano-midi-upload-only trong .env phục vụ đồng bộ MIDI, không dùng để dựng stack. GitHub cần quyền quản lý Actions variables trên hai repo. Không chép khóa AWS hoặc PAT vào workflow.

## 2. Lấy mã nguồn

Chạy trong thư mục mới sau khi owner đã merge các file triển khai vào main. Lần đầu có thể chạy bước 3 và 4 ngay từ nhánh PR của backend trước khi merge để lần push main đầu tiên có sẵn cấu hình.

```bash
git clone --branch main https://github.com/Lindis0804/piano-god.git piano-coach
git clone --branch main https://github.com/Lindis0804/piano-god.front-end.git
cd piano-coach
```

Các lệnh còn lại chạy từ thư mục piano-coach. Nếu dùng repo khác, cập nhật tên owner, ID owner và ID repo trong [stack.py](../deploy/stack.py) cùng tên repo trong [configure-github.sh](../deploy/configure-github.sh). Hai repo gốc dùng [OIDC subject có ID bất biến](https://docs.github.com/en/actions/reference/security/oidc) và ref chính xác refs/heads/main.

## 3. Dựng hạ tầng

```bash
python3 deploy/stack.py > /tmp/piano-god-stack.json
aws cloudformation validate-template --template-body file:///tmp/piano-god-stack.json
bash deploy/provision.sh
aws cloudformation describe-stacks --stack-name piano-god --query 'Stacks[0].Outputs' --output table
```

[provision.sh](../deploy/provision.sh) chọn VPC mặc định và subnet mặc định theo AZ, tìm AMI x86_64 từ SSM, dùng lại OIDC provider GitHub nếu có, tạo hoặc cập nhật stack piano-god và đợi máy xuất hiện Online trong Systems Manager. Nếu không có VPC mặc định, đặt PIANO_VPC và PIANO_SUBNET trước khi chạy script. Subnet cần route qua Internet Gateway để tải image và kết nối SSM. Khi cập nhật, script giữ lại tham số mạng, AMI và provider đã chọn.

Stack tạo hai kho ECR chỉ giữ 10 image mới nhất mỗi kho, hai IAM role cho Actions, hai SSM Command document và instance profile cho EC2. Cloud-init cài Docker, tạo network piano, sinh DJANGO_SECRET_KEY trên máy và chuẩn bị /var/lib/piano. Script [release.sh](../deploy/release.sh) được nhúng trong từng document. Khi sửa script này, chạy lại bước 3 và 4 để cập nhật hạ tầng.

## 4. Cấu hình hai repo

```bash
bash deploy/configure-github.sh
gh variable list --repo Lindis0804/piano-god
gh variable list --repo Lindis0804/piano-god.front-end
```

Script ghi PIANO_REGION, PIANO_INSTANCE, PIANO_ROLE, PIANO_IMAGE và PIANO_DOCUMENT từ Outputs. Mỗi repo chỉ có quyền ghi vào kho ECR của mình và gọi document tương ứng trên EC2. Document nhận duy nhất digest SHA-256. AWS cấp thông tin xác thực ngắn hạn qua [GitHub OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).

## 5. Build và phát hành

PR vào main chỉ build image. Khi owner merge, workflow .github/workflows/ec2.yml trong từng repo tự chạy. Merge API trước rồi web. Nếu các file đã nằm trên main khi tạo lại stack, phát hành lại như sau.

```bash
gh workflow run ec2.yml --ref main --repo Lindis0804/piano-god
gh run list --workflow ec2.yml --repo Lindis0804/piano-god --limit 3
gh workflow run ec2.yml --ref main --repo Lindis0804/piano-god.front-end
gh run list --workflow ec2.yml --repo Lindis0804/piano-god.front-end --limit 3
```

GitHub runner build Linux amd64. Backend cài logicxkit theo commit trong pyproject.toml, Gunicorn và libsndfile. Frontend biên dịch sfizz bằng Emscripten 3.1.74 với 30 sample Salamander Lite rồi chạy npm ci và Vite. Docker build không đưa .env, bộ dữ liệu crawler hoặc file WebAssembly của máy cá nhân vào image.

Để tự build trên máy có Docker, dùng hai lệnh dưới đây. Không cần mở Docker Desktop để chạy GitHub Actions. Khi mở Desktop, các container cũ có chính sách unless-stopped có thể tự khởi động.

```bash
docker build --platform linux/amd64 -t piano-api:local .
docker build --platform linux/amd64 -t piano-web:local ../piano-god.front-end
```

## 6. Truy cập và vận hành

```bash
stack_output() {
  aws cloudformation describe-stacks --stack-name piano-god \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}
instance=$(stack_output InstanceId)
aws ssm start-session --target "$instance" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["8080"],"localPortNumber":["8080"]}'
```

Giữ terminal mở. Truy cập [piano](http://localhost:8080/), [health](http://localhost:8080/health) và [Swagger](http://localhost:8080/docs). Caddy chuyển tiếp /midi/upload đến Django. File .band, MIDI, CSV và log.json nằm trên EC2 tại /var/lib/piano. Thư mục này không được phục vụ qua web. Dữ liệu chưa tự đồng bộ sang S3.

Khi cần xem log, dừng đường hầm bằng Ctrl+C rồi chạy các lệnh sau. Nếu đổi terminal, đặt lại AWS_PROFILE, AWS_REGION, hàm stack_output và biến instance.

```bash
aws ssm start-session --target "$instance"
# Các lệnh trong shell EC2
sudo cloud-init status --long
sudo docker ps -a
sudo docker logs --tail 50 piano-api
sudo docker logs --tail 50 piano-web
sudo du -sh /var/lib/piano
df -h /
exit
```

## 7. Khôi phục bản trước

SSM dùng flock để hai lần deploy không thay container đồng thời. Có gián đoạn ngắn khi đổi bản. Nếu container mới không healthy, script khởi động lại bản ngay trước đó khi có. Khi deploy lần đầu chưa có bản dự phòng. Để chủ động quay về một image còn trong ECR, chọn Api hoặc Web và nhập digest từ bảng.

```bash
service=Api
image=$(stack_output "${service}Image")
document=$(stack_output "${service}Release")
aws ecr describe-images --repository-name "${image#*/}" \
  --query 'imageDetails[*].[imagePushedAt,imageTags[0],imageDigest]' --output table
read -r digest
command_id=$(aws ssm send-command --instance-ids "$instance" --document-name "$document" \
  --parameters "Digest=$digest" --query Command.CommandId --output text)
aws ssm list-command-invocations --command-id "$command_id" --details
```

Lặp lại lệnh cuối cho tới khi trạng thái là Success hoặc Failed. Lần phát hành tiếp theo lấy lại mã trên main. Để giữ bản sửa lâu dài, đưa thay đổi qua PR vào main.

## 8. Dừng máy hoặc tháo hạ tầng

Dừng khi không sử dụng. EBS và ECR vẫn có thể tính phí. Khởi động lại trước khi phát hành tiếp.

```bash
aws ec2 stop-instances --instance-ids "$instance"
# Khi cần chạy lại
aws ec2 start-instances --instance-ids "$instance"
```

Nếu tháo hạ tầng, dừng ghi dữ liệu và lưu snapshot trước. Các lệnh này chấm dứt instance và xóa role triển khai.

```bash
aws ec2 stop-instances --instance-ids "$instance"
aws ec2 wait instance-stopped --instance-ids "$instance"
volume=$(aws ec2 describe-instances --instance-ids "$instance" \
  --query 'Reservations[0].Instances[0].BlockDeviceMappings[0].Ebs.VolumeId' --output text)
snapshot=$(aws ec2 create-snapshot --volume-id "$volume" --description piano-god-backup \
  --query SnapshotId --output text)
aws ec2 wait snapshot-completed --snapshot-ids "$snapshot" && \
  aws cloudformation delete-stack --stack-name piano-god
```

Stack giữ lại ổ EBS, ECR và OIDC provider. Lưu ID volume và snapshot, kiểm tra phí lưu trữ sau khi tháo stack. Máy mới có ổ đĩa mới. Để phục hồi dữ liệu, gắn volume cũ hoặc bản sao từ snapshot trong cùng AZ, mount chỉ đọc và chép /var/lib/piano sang máy mới với UID/GID 10001 trước khi triển khai API.
