FROM golang:alpine AS builder
WORKDIR /app
COPY go.mod go.sum ./
COPY services/mock-smtp ./services/mock-smtp
RUN CGO_ENABLED=0 GOOS=linux go build -o /mock-smtp ./services/mock-smtp

FROM alpine:3.20
COPY --from=builder /mock-smtp /mock-smtp
EXPOSE 8082
ENTRYPOINT ["/mock-smtp"]
