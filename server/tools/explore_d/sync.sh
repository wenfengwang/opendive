#!/bin/sh
cd /home/user/workspace/worktrees/d-bases/server && tar czf /tmp/sdsrc.tgz src tools && gcloud compute scp /tmp/sdsrc.tgz opendive-gpu-4:/home/user/work/trackD/ --project paddock-staging-261123 --zone europe-west4-a 2>&1 | tail -1
gcloud compute ssh opendive-gpu-4 --project paddock-staging-261123 --zone europe-west4-a --command 'cd /home/user/work/trackD && rm -rf server && mkdir server && tar xzf sdsrc.tgz -C server && chmod +x server/tools/explore_d/*.sh' 2>&1 | grep -v "Using private"
