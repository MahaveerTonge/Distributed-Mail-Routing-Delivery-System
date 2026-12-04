FROM golang:alpine AS builder
WORKDIR /app
COPY go.mod go.sum ./
RUN go mod download
COPY services/edge-ingestion ./services/edge-ingestion
RUN CGO_ENABLED=0 GOOS=linux go build -o /edge-ingestion ./services/edge-ingestion

FROM alpine:latest
RUN apk add --no-cache ca-certificates
COPY --from=builder /edge-ingestion /edge-ingestion
EXPOSE 8080
ENTRYPOINT ["/edge-ingestion"]