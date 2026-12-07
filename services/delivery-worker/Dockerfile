FROM golang:alpine AS builder
WORKDIR /app
COPY go.mod go.sum ./
RUN go mod download
COPY services/delivery-worker ./services/delivery-worker
RUN CGO_ENABLED=0 GOOS=linux go build -o /delivery-worker ./services/delivery-worker

FROM alpine:3.20
RUN apk add --no-cache ca-certificates
COPY --from=builder /delivery-worker /delivery-worker
EXPOSE 9091
ENTRYPOINT ["/delivery-worker"]
