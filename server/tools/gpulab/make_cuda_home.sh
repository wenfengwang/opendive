#!/bin/bash
# The pip CUDA 13 toolkit (nvidia/cu13) has lib/ and no unversioned libcudart.so; SGLang's JIT kernels link with
# -L$CUDA_HOME/lib64 -lcudart. This builds $G/cuda13 out of symlinks into the pip toolkit.
G=${G:-$HOME/work/gpulab}; P=$G/venv/lib/python3.12/site-packages/nvidia/cu13; C=$G/cuda13
mkdir -p $C/lib64
for d in bin include nvvm cccl; do ln -sfn $P/$d $C/$d; done
for f in $P/lib/*; do ln -sf $f $C/lib64/$(basename $f); done
ln -sf $P/lib/libcudart.so.13 $C/lib64/libcudart.so
ln -sfn $C/lib64 $C/lib
ls $C $C/lib64 | head -5
