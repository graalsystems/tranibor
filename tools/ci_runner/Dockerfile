# SPDX-License-Identifier: Apache-2.0
# The runner of the repository's two long Python jobs. One container = one job, then it is destroyed.
# Nothing of the host is mounted: no home, no key, no Docker socket.
FROM pgvector/pgvector:0.8.1-pg16@sha256:33198da2828a14c30348d2ccb4750833d5ed9a44c88d840a0e523d7417120337
ARG RUNNER=2.339.0 RUNNER_SHA=f0838d46be1acab720e7d01fdb60ff7b3b5b6c763c3de9d045aadfcbbb4a1599
ARG HELM=4.3.2 KUBECTL=1.37.3 NODE=24.22.3 PWSH=7.6.10
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git jq make build-essential libicu72 libssl3 zlib1g shellcheck nginx-light \
      systemd xz-utils unzip zip procps openssh-client gawk file tini python3 \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; cd /tmp; get() { curl -fsSL --retry 5 -o "$1" "$2"; }; \
    get helm.tgz https://get.helm.sh/helm-v$HELM-linux-amd64.tar.gz; get helm.sum https://get.helm.sh/helm-v$HELM-linux-amd64.tar.gz.sha256sum; \
    echo "$(cut -d' ' -f1 helm.sum)  helm.tgz" | sha256sum -c; tar xzf helm.tgz; mv linux-amd64/helm /usr/local/bin/; \
    get /usr/local/bin/kubectl https://dl.k8s.io/release/v$KUBECTL/bin/linux/amd64/kubectl; \
    echo "$(curl -fsSL https://dl.k8s.io/release/v$KUBECTL/bin/linux/amd64/kubectl.sha256)  /usr/local/bin/kubectl" | sha256sum -c; chmod +x /usr/local/bin/kubectl; \
    get node.txz https://nodejs.org/dist/v$NODE/node-v$NODE-linux-x64.tar.xz; \
    curl -fsSL https://nodejs.org/dist/v$NODE/SHASUMS256.txt | grep "node-v$NODE-linux-x64.tar.xz" | sed 's/  .*/  node.txz/' | sha256sum -c; \
    tar xJf node.txz -C /usr/local --strip-components=1; \
    mkdir /opt/pwsh; get pwsh.tgz https://github.com/PowerShell/PowerShell/releases/download/v$PWSH/powershell-$PWSH-linux-x64.tar.gz; \
    tar xzf pwsh.tgz -C /opt/pwsh; chmod +x /opt/pwsh/pwsh; ln -s /opt/pwsh/pwsh /usr/local/bin/pwsh; rm -rf /tmp/*
# The Docker client and Compose, no daemon: the suite reads compose files with them.
COPY --from=docker:29.4-cli@sha256:51e23845f5caff1e688a2fae003b0c69d635c9200ad544731db1593731df1d3a /usr/local/bin/docker /usr/bin/docker
COPY --from=docker:29.4-cli@sha256:51e23845f5caff1e688a2fae003b0c69d635c9200ad544731db1593731df1d3a /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
RUN useradd -m -u 1001 runner && mkdir /runner && cd /runner \
 && curl -fsSL -o r.tgz https://github.com/actions/runner/releases/download/v$RUNNER/actions-runner-linux-x64-$RUNNER.tar.gz \
 && echo "$RUNNER_SHA  r.tgz" | sha256sum -c && tar xzf r.tgz && rm r.tgz && chown -R runner /runner
COPY entrypoint.sh /entrypoint.sh
ENV POSTGRES_USER=tranibor POSTGRES_PASSWORD=tranibor POSTGRES_DB=tranibor_test PGDATA=/pgdata
ENTRYPOINT ["tini", "-g", "--", "/entrypoint.sh"]
