variable "OCI_DIR" {
  default = ".cache/build"
}

group "default" {
  targets = ["backend", "frontend"]
}

target "backend" {
  context    = "."
  dockerfile = "Dockerfile"
  tags       = ["fastapi-demo:dev"]
  output     = ["type=oci,dest=${OCI_DIR}/backend.tar"]
}

target "frontend" {
  context    = "./frontend"
  dockerfile = "Dockerfile"
  tags       = ["fastapi-demo-frontend:dev"]
  output     = ["type=oci,dest=${OCI_DIR}/frontend.tar"]
}
