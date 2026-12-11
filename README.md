# CloudCart

An online store for mobiles, grocery, shoes and furniture, with prices in rupees. It runs as six small Python services behind an nginx frontend on Kubernetes (EKS), with order emails handled by a Lambda function. Terraform builds the AWS side and GitHub Actions ships the code.

## What it does

Customers can browse and search products, save favourites, add to cart, apply coupons, pay by UPI, card or cash on delivery, and track or cancel orders. An admin account can add products, restock items and move orders through packed, shipped and delivered.

Payments are simulated, so no real money moves.

## Architecture
<img width="1752" height="897" alt="CloudCart DevOps Architecture Pipeline (1)" src="https://github.com/user-attachments/assets/1afe4e66-6005-4eec-a76d-27f723e24dac" />



## How it's put together

```
browser -> ingress -> frontend (nginx) -> user, product, cart, order, inventory, payment services -> PostgreSQL
                                                       order service -> API Gateway -> Lambda (notifications)
```

| Service | Job |
|---|---|
| user | sign up, login, profile, saved address (JWT) |
| product | catalogue, categories, search, admin edits |
| cart | cart items, coupons, totals |
| order | checkout, order history, cancel, status updates |
| inventory | stock levels, reservation, restock, low-stock log |
| payment | payment attempts, refunds, transaction history |
| lambda/notification | builds and sends order emails |

When someone places an order, the order service reads the cart, reserves stock in a single database update (so the last unit can't be sold twice), takes payment, saves the order and clears the cart. If payment fails, the stock goes back. Sending the same `Idempotency-Key` twice returns the same order instead of creating a second one.

## Run it locally

You need Docker with Compose.

```bash
docker compose up --build
```

The store is at http://localhost:8080. Each service also has API docs at ports 8001 to 8006 (`/docs`).

- Admin login: `admin@cloudcart.in` / `Admin@123` (set `ADMIN_PASSWORD` to change it)
- Coupons: `CLOUD12` (12% off, up to ₹5,000), `NAMASTE10` (10% off above ₹999, up to ₹3,000), `FESTIVE500` (₹500 off above ₹5,000)
- To see a failed payment, use a UPI id with `fail` in it (like `fail@upi`), or a card ending in `0000`
- `bash scripts/smoke.sh` runs a full order through the running stack (needs `curl` and `jq`)

## Product photos

The store looks for a photo at `frontend/images/<product-name>.png`. Where there isn't one, it shows a simple drawing instead, so nothing breaks.

To add photos, put the image links next to each name in `frontend/images/sources.txt`, run `bash scripts/fetch-images.sh`, then rebuild the frontend image. Use photos you have the right to use.

## Deploy to AWS

You need the AWS CLI, Terraform 1.9 or newer, kubectl, helm and Docker. Remember to run `terraform destroy` when you're finished, as EKS and the NAT gateway cost money while they exist.

1. Create the infrastructure:
   ```bash
   cd terraform
   cp terraform.tfvars.example terraform.tfvars   # fill in github_repo, alert_email, notify_token
   terraform init && terraform apply
   ```
2. Point kubectl at the cluster: `$(terraform output -raw kubeconfig_command)`
3. In `k8s/secret.yaml`, replace every `CHANGE_ME` (use the same `NOTIFY_TOKEN` you gave Terraform). Put the `notification_url` output into `k8s/configmap.yaml`.
4. Build and push the images to ECR. Pushing to `main` does this for you once step 7 is done. To do it by hand:
   ```bash
   export ECR_REGISTRY=$(terraform output -raw ecr_registry) IMAGE_TAG=v1
   aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin $ECR_REGISTRY
   for s in user product cart order inventory payment; do
     docker build -t $ECR_REGISTRY/cloudcart/$s-service:$IMAGE_TAG ../services/$s-service
     docker push $ECR_REGISTRY/cloudcart/$s-service:$IMAGE_TAG
   done
   docker build -t $ECR_REGISTRY/cloudcart/frontend:$IMAGE_TAG ../frontend
   docker push $ECR_REGISTRY/cloudcart/frontend:$IMAGE_TAG
   ```
5. Install metrics-server (needed by the autoscaler) and the NGINX ingress controller:
   ```bash
   kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
   helm upgrade --install ingress-nginx ingress-nginx --repo https://kubernetes.github.io/ingress-nginx \
     --namespace ingress-nginx --create-namespace
   ```
6. Deploy, from the repo root:
   ```bash
   kubectl apply -f k8s/namespace.yaml -f k8s/secret.yaml -f k8s/configmap.yaml -f k8s/postgres.yaml -f k8s/service.yaml
   envsubst '${ECR_REGISTRY} ${IMAGE_TAG}' < k8s/deployment.yaml | kubectl apply -f -
   kubectl apply -f k8s/ingress.yaml -f k8s/hpa.yaml
   kubectl -n ingress-nginx get svc ingress-nginx-controller   # the EXTERNAL-IP is your store's address
   ```
7. For CI/CD, add the `github_actions_role_arn` output as a repository secret called `AWS_ROLE_ARN`. Every push to `main` then tests, builds, scans, pushes and rolls out. The pipeline never applies `secret.yaml`.

## Things worth demonstrating

- **Traffic spike:** generate load against the frontend and watch `kubectl -n cloudcart get hpa -w`
- **Crashed pod:** `kubectl -n cloudcart delete pod -l app=order-service` and watch Kubernetes replace it
- **New release:** push to `main` and follow `kubectl -n cloudcart rollout status deploy/frontend`
- **Failed payment:** pay with `fail@upi`; the stock is released and the cart is kept
- **Duplicate order:** send the same `Idempotency-Key` twice (see `scripts/smoke.sh`)
- **Low stock:** product 7 starts with 4 units; order one and `kubectl -n cloudcart logs deploy/inventory-service | grep LOW_STOCK`
- **Monitoring and cost:** Container Insights in CloudWatch, the node CPU alarm, and the budget email at 80% of `monthly_budget_usd`

## Folder layout

```
services/       the six Python services (main.py, requirements.txt, Dockerfile each)
frontend/       the storefront and its nginx config
lambda/         notification function
k8s/            Kubernetes manifests
terraform/      AWS infrastructure
scripts/        smoke test and image downloader
.github/        CI/CD workflows
docker-compose.yml
```

## Known limits

- The database in `k8s/postgres.yaml` stores data in an `emptyDir`, so it is wiped if that pod restarts. Use RDS and update `DATABASE_URL` for anything real.
- `k8s/secret.yaml` only holds placeholders. Use AWS Secrets Manager for real secrets.
- There's no HTTPS yet. Add a domain and a certificate before sharing the link.
- Check that `cluster_version` in `terraform/variables.tf` is still a supported EKS version when you deploy.
