FROM debian:bookworm-slim

ARG APT_MIRROR=http://mirror-linux.runflare.com

RUN set -eux; \
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
      if [ -f "$f" ]; then \
        sed -i "s|http://deb.debian.org|${APT_MIRROR}|g; s|https://deb.debian.org|${APT_MIRROR}|g; s|http://security.debian.org|${APT_MIRROR}|g; s|https://security.debian.org|${APT_MIRROR}|g" "$f"; \
      fi; \
    done; \
    apt-get update && apt-get install -y \
    curl \
    ca-certificates \
    git \
    libstdc++6 \
    libgcc-s1 \
    unzip \
    && rm -rf /var/lib/apt/lists/*

ENV HUGO_VERSION 0.148.1

RUN curl -L https://github.com/gohugoio/hugo/releases/download/v${HUGO_VERSION}/hugo_extended_${HUGO_VERSION}_Linux-64bit.tar.gz \
    -o hugo.tar.gz \
 && tar -xzf hugo.tar.gz \
 && mv hugo /usr/local/bin/hugo \
 && chmod +x /usr/local/bin/hugo \
 && rm hugo.tar.gz

WORKDIR /site
VOLUME ["/site"]
CMD ["hugo"]

#CMD ["server", "--bind", "0.0.0.0", "--buildDrafts", "--watch"]

