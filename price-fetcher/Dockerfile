FROM registry.hpc.ut.ee/mirror/library/alpine

RUN apk add --no-cache python3 py3-requests tzdata

COPY fetch_prices.py /root/fetch_prices.py

CMD ["/usr/bin/python3", "/root/fetch_prices.py"]
