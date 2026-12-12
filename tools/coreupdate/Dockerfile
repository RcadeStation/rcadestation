# The RcadeStation core updater (see updater.sh): rebuilds patched cores when
# their upstream source changes and hands the builds to RcadeStation to test.
# It drives Docker on the host (the cores/ build image), so it needs the
# Docker socket. Optional: about 50 MB, plus the 2 GB build image it makes.
FROM docker:27-cli
RUN apk add --no-cache curl jq
COPY updater.sh /app/updater.sh
CMD ["sh", "/app/updater.sh"]
