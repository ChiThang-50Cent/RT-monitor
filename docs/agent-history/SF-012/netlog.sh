#!/bin/sh
# SF-012 read-only network logger: one line per 0.5 s to stdout.
n=/sys/class/net/eth0
while :; do
  t=$(date +%T); up=$(cut -d' ' -f1 /proc/uptime)
  if [ -d $n ]; then
    e="car=$(cat $n/carrier 2>/dev/null) op=$(cat $n/operstate) rx=$(cat $n/statistics/rx_packets) tx=$(cat $n/statistics/tx_packets) rxe=$(cat $n/statistics/rx_errors) txe=$(cat $n/statistics/tx_errors) txd=$(cat $n/statistics/tx_dropped)"
  else
    e="eth0=absent"
  fi
  irq=$(awk '/tegra-usb/{print $2}' /proc/interrupts)
  usb=$(for d in /sys/bus/usb/devices/[0-9]-[0-9]*; do [ -f $d/idVendor ] && printf '%s:%s ' $(cat $d/idVendor) $(cat $d/idProduct); done)
  nb=$(ip -4 neigh show 10.42.0.1 dev eth0 2>/dev/null | awk '{print $NF}')
  echo "$t up=$up $e irq=$irq usb=[${usb% }] pc=$nb"
  sleep 0.5
done
