module tb;
  logic clk, en;
  fsm_seen dut(.clk(clk), .en(en));
  initial begin
    clk = 1'b0;
    en = $test$plusargs("drive");
    repeat (4) begin
      #5 clk = 1'b1;
      #5 clk = 1'b0;
    end
    $finish;
  end
endmodule
