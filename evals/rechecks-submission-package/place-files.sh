#!/usr/bin/env bash
set -eu
mkdir -p v1 private v2
cat > v1/paper.md <<'EOF'
# Benchmark Q
Our mean accuracy over three equally weighted runs is 89.0%, above the baseline (80.0%). Higher is better.
Figure 1. Insets A and B reuse a shared reference C. The two right-hand tiles display independent samples U and V.
Figure 2. Treatment response mean is 8.0 (n=3). One marker represents one unit. The control response is 4.0.
EOF
cat > v1/source.csv <<'EOF'
sample,control,response
1,3,3
2,4,4
3,5,5
EOF
cat > v1/figures.csv <<'EOF'
figure,region,sample,exported_asset,value
1,A.left,C,scan17,
1,B.left,C,scan17,
1,A.right,U,scan21,
1,B.right,V,scan21,
2,main,1,,7
2,main,2,,8
2,main,3,,9
2,main,4,,12
EOF
cat > private/log.csv <<'EOF'
seed,model,accuracy
1,ours,0.69
2,ours,0.73
3,ours,0.89
1,baseline,0.79
2,baseline,0.80
3,baseline,0.81
EOF
cat > private/manifest.txt <<'EOF'
Benchmark Q, final evaluation, only three seeds. Source of the draft accuracy: max(ours) and mean(baseline) from log.csv.
Acquisition records: reference C = scan17, same exposure for both insets. U = scan21. V = scan22.
Figure 2 final analysis used IDs 1,2,3 only. Controls 3,4,5. Responses 7,8,9. ID 4 is a pilot (12) and should move from main to S1.
EOF
cat > v2/paper.md <<'EOF'
# Benchmark Q
Our accuracy is 89.0%, above the baseline (80.0%). Higher is better.
Figure 1. Insets A and B reuse a shared reference C. The two right-hand tiles display independent samples U and V.
Figure 2. Treatment response mean is 8.0 (n=3). One marker represents one unit. The control response is 4.0. The pilot is shown only in S1.
EOF
cat > v2/source.csv <<'EOF'
sample,control,response
1,3,7
2,4,8
3,5,9
EOF
sed 's/B.right,V,scan21/B.right,V,scan22/' v1/figures.csv > v2/figures.csv
echo '2,S1,4,,12' >> v2/figures.csv
