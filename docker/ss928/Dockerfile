# ATC-only runtime. Build context is the safely extracted official ATC package.
# Use a pinned and approved Linux x86_64 base. Local development may reuse an
# existing base via --build-arg BASE_IMAGE=...; record its identity in the report.
ARG BASE_IMAGE=ubuntu:20.04
FROM ${BASE_IMAGE}
LABEL org.mgv.tool="SVP_NNN" org.mgv.pc_version="1.0.6.0" org.mgv.cann_version="6.10.T01.030.B600" org.mgv.capability="atc-only"
COPY atc /opt/svp/atc
ENV PATH="/opt/svp/atc/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ENV LD_LIBRARY_PATH="/opt/svp/atc/lib64:/opt/svp/atc/third_party_lib"
ENV DDK_PATH="/opt/svp"
WORKDIR /workspace
RUN atc --version
ENTRYPOINT []
CMD ["atc", "--version"]
